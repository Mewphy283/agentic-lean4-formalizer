"""Explicit, offline imports and decisions for one isolated observation ledger."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path

if __package__:
    from ._common import TOKEN_FIELDS, append_run_entries
    from ._host_usage import host_entries
    from ._observations import codex_reply, counts
else:
    from _common import TOKEN_FIELDS, append_run_entries
    from _host_usage import host_entries
    from _observations import codex_reply, counts


WRITE_FIELDS = ("cache_write_tokens", "ttl_30m_tokens", "ttl_12h_tokens")


def add_record_args(parser):
    group = parser.add_argument_group("isolated observations (require --run-id)")
    keys = []
    def add(flag, **kw):
        keys.append(group.add_argument(flag, default=None, **kw).dest)
    add("--event", choices=("start", "finish", "call", "human", "review", "decision",
                            "revision", "queue", "other"))
    add("--from-codex-json", type=Path, help="one saved Codex exec --json stdout per attempt")
    add("--user-step", type=int, help="Antigravity USER_INPUT step index, through the next user boundary")
    add("--human-complete", action="store_true", help="finish only, attest complete intervention log")
    add("--blocked", choices=("yes", "no"))
    for flag in ("event-id", "parent-id", "session-id", "observed-session", "retry-of",
                 "evidence", "version", "at", "started-at", "ended-at"):
        add("--" + flag)
    for flag in ("generation", "counter-start", "counter-end"):
        add("--" + flag, type=int)
    for key in WRITE_FIELDS:
        add("--"+key.replace("_","-"), type=int)
    parser.set_defaults(run_fields=keys)


def _timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("timestamps require a timezone")
    return dt.astimezone(timezone.utc)


def _external(a, row, supplied):
    row.update(backend=a.backend or "external", model=a.model, reasoning_effort=a.reasoning_effort,
               server_model=None, server_effort=None, session_id=a.session_id, rounds=1,
               retry_of=a.retry_of, outcome=a.outcome or "completed")
    if a.role == "human" or a.rounds not in (None, 1):
        raise ValueError("record one model attempt per call")
    if row["outcome"] not in ("completed", "error", "timeout", "cancelled"):
        raise ValueError("call outcome must be completed, error, timeout or cancelled")
    final = row["outcome"] == "completed"
    if a.from_codex_json:
        if supplied or a.generation is not None or a.observed_session is not None:
            raise ValueError("do not mix Codex receipts and manual counters")
        data = a.from_codex_json.read_bytes()
        _, usage, meta, complete = codex_reply(data)
        if a.session_id and meta["session_id"] and meta["session_id"] != a.session_id:
            raise ValueError("Codex thread mismatch")
        if final and not complete:
            raise ValueError("incomplete CLI stream: specify --outcome timeout, error or cancelled")
        row.update(meta, backend="codex-exec")
        row.update(counts(usage, final=final))
    elif a.counter_end is not None or a.counter_start is not None:
        if (not a.session_id or not a.observed_session or a.generation is None
                or any(getattr(a, k) is not None for k in ("tokens", *TOKEN_FIELDS, *WRITE_FIELDS))):
            raise ValueError("use a single counter with --session-id --observed-session --generation")
        row.update(generation=a.generation, counter_start=a.counter_start, counter_end=a.counter_end,
                   observed_session=a.observed_session)
        if a.session_id != a.observed_session:
            row.update(counts({}), usage_note="thread_mismatch", counter_end=None)
        elif None in (a.counter_start, a.counter_end):
            row.update(counts({}), usage_note="missing_boundary")
        elif a.counter_start > a.counter_end:
            row.update(counts({}), usage_note="counter_reset")
        else:
            row.update(counts({"tokens": a.counter_end - a.counter_start}, final=final))
    else:
        if a.observed_session is not None or a.generation is not None:
            raise ValueError("counter options require a counter reading")
        row.update(counts({k: getattr(a, k) for k in ("tokens", *TOKEN_FIELDS, *WRITE_FIELDS)}, final=final))
        if row["usage_note"] == "reported_total_differs":
            raise ValueError("total must equal inclusive input plus output")
    return row


def record_run(cfg, a, attribution):
    extras = {key for key in a.run_fields if getattr(a, key) is not None}
    values = [getattr(a, key) for key in ("tokens", *TOKEN_FIELDS, *WRITE_FIELDS, "counter_start", "counter_end")]
    supplied = any(v is not None for v in values)
    if any(v is not None and v < 0 for v in [*values, a.generation]):
        raise ValueError("counts and generation must be nonnegative")
    base = dict(attribution, run_id=cfg.run_id, role=a.role, module=a.module, target=a.target,
                independence=a.independence)
    progress = {}
    if a.from_transcript:
        if (supplied or extras - {"session_id", "user_step"} or a.rounds is not None
                or a.elapsed_s is not None or a.model or a.reasoning_effort or a.outcome or a.role == "human"):
            raise ValueError("transcript values cannot be overridden")
        if a.user_step is None and not (a.since and a.until):
            raise ValueError("choose --user-step or a bounded --since and --until window")
        fmt, entries = host_entries(a.from_transcript, session_id=a.session_id, fmt=a.transcript_format,
                                    since=a.since, until=a.until, inclusive_since=a.inclusive_since,
                                    user_step=a.user_step, progress=progress)
        if not entries:
            raise ValueError("no host receipts in scope")
        for row in entries:
            row.update(base, backend=a.backend or fmt, stage=a.stage or "orchestration")
        if a.user_step is not None:
            for row in entries:
                row["user_step"] = a.user_step
            if progress.get("closed_by_next_user"):
                # Keep proof of the cutoff even if no new usage arrived since the snapshot.
                entries.append(dict(kind="host_boundary", run_id=cfg.run_id, session_id=a.session_id,
                                    user_step=a.user_step, stage="next_user", evidence=entries[-1]["event_id"],
                                    event_id="closed-" + entries[0]["event_id"]))
    else:
        if a.user_step is not None or a.since or a.until or a.inclusive_since:
            raise ValueError("host boundaries require --from-transcript")
        kind = a.event or ("human" if a.role == "human" else "call")
        boundary = kind in ("start", "finish")
        if not boundary and not a.event_id:
            raise ValueError("supply a stable --event-id for this event")
        row = dict(base, kind=kind, event_id=a.event_id or kind, parent_id=a.parent_id,
                   version=a.version, evidence=a.evidence, stage=a.stage or kind, outcome=a.outcome)
        if a.at:
            row["ts"] = _timestamp(a.at).isoformat()
        if a.started_at or a.ended_at:
            if not (a.started_at and a.ended_at) or a.elapsed_s is not None:
                raise ValueError("use both interval endpoints without --elapsed-s")
            start, end = _timestamp(a.started_at), _timestamp(a.ended_at)
            if end < start:
                raise ValueError("negative interval")
            row.update(started_at=start.isoformat(), ended_at=end.isoformat(), elapsed_s=(end-start).total_seconds())
            row.setdefault("ts", row["ended_at"])
        elif a.elapsed_s is not None:
            if a.elapsed_s < 0 or not math.isfinite(a.elapsed_s):
                raise ValueError("invalid elapsed time")
            row["elapsed_s"] = a.elapsed_s
        if a.blocked:
            row["blocked"] = a.blocked == "yes"
        if a.human_complete and kind != "finish":
            raise ValueError("--human-complete is a finish declaration")
        if kind == "finish":
            row["human_complete"] = bool(a.human_complete)
        if kind == "call":
            _external(a, row, supplied)
        elif supplied or extras & {"from_codex_json", "retry_of", "generation", "observed_session"}:
            raise ValueError("model counts and receipt flags require a call")
        if kind in ("human", "review", "revision", "decision"):
            if kind == "revision":
                row.update(model=a.model, reasoning_effort=a.reasoning_effort)
            if not a.stage or not a.target or not a.evidence or not a.outcome:
                raise ValueError("record type, issue, evidence ID and result with --stage --target --evidence --outcome")
            if kind == "human" and a.role != "human":
                raise ValueError("only a human intervention may use --event human")
        if kind != "call" and a.session_id:
            row["session_id"] = a.session_id
        entries = [row]
    if a.dry_run:
        print(json.dumps(entries, indent=2, ensure_ascii=False))
        return 0
    written = append_run_entries(cfg.ledger_path, entries)
    observed = sum(r["kind"] != "host_boundary" for r in entries)
    print(f"Recorded {written} new event(s) from {observed} observation(s).")
    if a.user_step is not None:
        if progress.get("closed_by_next_user"):
            print("Stopped before the next USER_INPUT.")
        else:
            print("Snapshot through current EOF. Re-import after the final host response is persisted.")
    return 0
