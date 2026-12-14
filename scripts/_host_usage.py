"""Read host receipts without persisting transcript content or inferred durations."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

if __package__:
    from ._common import TRANSCRIPT_FORMATS, split_model_effort
else:
    from _common import TRANSCRIPT_FORMATS, split_model_effort


def _label(value):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:+-]{0,127}", value):
        return value


def _count(n):
    return n if type(n) is int and n >= 0 else None


def _object(value):
    return value if isinstance(value, dict) else {}


def _utc(value):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo:
            return dt.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        pass


def _sum(*values):
    known = [n for n in values if n is not None]
    return sum(known) if known else None


def _counts(usage, fmt):
    """Return inclusive counts. Missing cache writes/reads leave a lower bound."""
    inp = _count(usage.get("input_tokens"))
    out = _count(usage.get("output_tokens"))
    reasoning = _count(usage.get("reasoning_output_tokens", usage.get("reasoning_tokens")))
    if fmt == "antigravity":
        cached = _count(usage.get("cache_read_tokens"))
        inputs = (inp, cached)
    elif fmt == "claude-code":
        cached = _count(usage.get("cache_read_input_tokens"))
        inputs = (inp, cached, _count(usage.get("cache_creation_input_tokens")))
    else:
        cached = _count(usage.get("cached_input_tokens", usage.get("cached_tokens")))
        inputs = (inp,)
    prompt = _sum(*inputs)
    incomplete = None in (*inputs, out)
    total = _count(usage.get("total_tokens")) if fmt == "codex" else None
    if total is not None and not incomplete and total != prompt + out:
        raise ValueError("inconsistent Codex token total")
    if total is None:
        total = _sum(prompt if prompt is not None else cached, out if out is not None else reasoning)
    else:
        incomplete = False
    counts = dict(tokens=total, prompt_tokens=prompt, completion_tokens=out,
                  cached_tokens=cached, reasoning_tokens=reasoning,
                  cache_write_tokens=_count(usage.get("cache_creation_input_tokens" if fmt=="claude-code"
                                                      else "cache_write_input_tokens")),
                  ttl_30m_tokens=_count(usage.get("ttl_30m_tokens")),
                  ttl_12h_tokens=_count(usage.get("ttl_12h_tokens")))
    return counts, "incomplete_receipt" if incomplete else None


def _codex(info, previous, switched):
    """Use consecutive comparable counters, never charge a whole initial snapshot."""
    last, note = _counts(_object(info.get("last_token_usage")), "codex")
    current, incomplete = _counts(_object(info.get("total_token_usage")), "codex")
    if incomplete:
        return None, last, "missing_counter", False
    end = current["tokens"]
    if any(n is not None and current[k] is not None and n > current[k] for k, n in last.items()):
        # A stale or inconsistent per-call reading cannot be a lower bound.
        last, note = dict.fromkeys(last), "inconsistent_receipt"
    if previous is None:
        if end == 0 and last["tokens"] is None:
            return current, current, None, False
        if end != last["tokens"] and note != "inconsistent_receipt":
            note = "missing_baseline"
        return current, last, note, False
    delta = {k: n - previous[k] if n is not None and previous[k] is not None else None
             for k, n in current.items()}
    if any(n is not None and n < 0 for n in delta.values()):
        return current, last, "counter_reset", False
    if delta["tokens"] == 0:
        return current, None, None, False
    # A matching per-call receipt disambiguates a context change.
    match = last["tokens"] == delta["tokens"] and not note
    mismatch = any(n is not None and last[k] is not None and last[k] != n
                   for k, n in delta.items())
    if match and not mismatch:
        return current, {k: n if n is not None else last[k] for k, n in delta.items()}, None, False
    if switched:
        return current, delta, "unattributed_change", True
    return current, delta, "counter_gap" if mismatch else None, False


def _schema(kind):
    if kind in ("PLANNER_RESPONSE", "USER_INPUT"):
        return "antigravity"
    if kind == "assistant":
        return "claude-code"
    if kind in ("session_meta", "turn_context", "event_msg", "thread.started", "turn.completed"):
        return "codex"


def host_entries(path, *, session_id, fmt="auto", since=None, until=None,
                 inclusive_since=False, user_step=None, progress=None):
    """Select an Antigravity user turn or a time window (since, until].

    Session IDs must be explicit even when absent in the source. Step indices
    default to one-based source lines. Event IDs never depend on filter bounds.
    An optional progress dict reports whether the next user turn was observed.
    """
    if not _label(session_id):
        raise ValueError("a valid --session-id is required")
    if fmt not in TRANSCRIPT_FORMATS:
        raise ValueError("unsupported transcript format")
    start, stop = _utc(since), _utc(until)
    if (since is not None and start is None) or (until is not None and stop is None):
        raise ValueError("transcript bounds need ISO timestamps with time zones")
    if start and stop and stop < start:
        raise ValueError("--until precedes --since")
    if user_step is not None and (_count(user_step) is None or start or stop or inclusive_since):
        raise ValueError("--user-step needs a nonnegative index and no time filters")

    detected = None if fmt == "auto" else fmt
    active = user_step is None
    closed = False
    entries = {}
    model = effort = previous = last_total = None
    switched = False
    generation = 0
    codex_kind = None
    seen = set()
    with Path(path).open("rb") as stream:
        for line, raw in enumerate(stream, 1):
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
                if not isinstance(obj, dict):
                    raise ValueError
            except ValueError:
                raise ValueError(f"invalid transcript JSONL at line {line}") from None
            kind = obj.get("type")
            payload = _object(obj.get("payload"))
            ids = [obj.get("sessionId"), obj.get("session_id")]
            if kind == "session_meta":
                ids.append(payload.get("id"))
            if kind in ("turn_context", "thread.started", "turn.completed") or (
                    kind == "event_msg" and payload.get("type") == "token_count"):
                ids.extend((obj.get("thread_id"), payload.get("thread_id"), payload.get("session_id")))
            if any(sid is not None and sid != session_id for sid in ids):
                raise ValueError("transcript session ID mismatch")
            schema = _schema(kind)
            if not schema:
                continue
            detected = detected or schema
            if detected != schema:
                raise ValueError("mixed or incorrect transcript format")
            step = _count(obj.get("step_index"))
            if user_step is not None:
                if schema != "antigravity":
                    raise ValueError("--user-step requires an Antigravity transcript")
                if kind == "USER_INPUT":
                    if active:
                        closed = True
                        break
                    active = step == user_step
                if not active:
                    continue
            if kind == "turn_context":
                new_model, suffix = split_model_effort(_label(payload.get("model")))
                new_effort = _label(payload.get("effort")) or suffix
                switched |= (model, effort) != (new_model, new_effort)
                model, effort = new_model, new_effort
                continue
            if kind in ("USER_INPUT", "session_meta", "thread.started"):
                continue
            if kind == "event_msg" and payload.get("type") != "token_count":
                continue
            digest = sha256(raw.rstrip(b"\r\n")).hexdigest()
            if schema == "codex":
                if codex_kind and codex_kind != kind:
                    raise ValueError("mixed Codex counter and turn receipts")
                codex_kind = kind
                if digest in seen:
                    continue
                seen.add(digest)

            key = f"step:{step}" if step is not None else f"line:{line}"
            counter_start = counter_end = None
            row_model, row_effort = model, effort
            if kind == "event_msg":
                counter_start = previous["tokens"] if previous else None
                current, counts, note, unattributed = _codex(_object(payload.get("info")), previous, switched)
                if counts is None:
                    continue
                # Missing snapshots break the interval. An unchanged re-emission
                # may restore the anchor but cannot be charged a second time.
                previous = current
                if current:
                    if counter_start is None and current["tokens"] == last_total:
                        continue
                    last_total = current["tokens"]
                    switched = False
                if note == "counter_reset":
                    generation += 1
                counter_end = current["tokens"] if current else None
                if unattributed:
                    row_model = row_effort = None
            elif kind == "turn.completed":
                counts, note = _counts(_object(obj.get("usage")), detected)
            else:
                message = _object(obj.get("message")) if kind == "assistant" else obj
                row_model, row_effort = split_model_effort(_label(message.get("model")))
                usage = _object(message.get("usage")) if kind == "assistant" else obj
                counts, note = _counts(usage, detected)
                if kind == "assistant" and isinstance(message.get("id"), str) and message["id"]:
                    key = "message:" + message["id"]

            dt = _utc(obj.get("created_at") if kind == "PLANNER_RESPONSE" else obj.get("timestamp"))
            if (start or stop) and dt is None:
                raise ValueError(f"missing transcript timestamp at line {line}")
            if start and (dt < start or (dt == start and not inclusive_since)):
                continue
            if stop and dt > stop:
                continue
            event_id = "host-" + sha256(f"{detected}/{session_id}/{key}".encode()).hexdigest()
            old = entries.get(event_id)
            if old:
                if old["source_sha256"] == digest:
                    continue
                if kind != "assistant":
                    raise ValueError("conflicting host step")
                if (old["completion_tokens"] or 0) > (counts["completion_tokens"] or 0):
                    continue
            status = "unknown" if counts["tokens"] is None else "partial" if note else "known"
            entries[event_id] = dict(
                kind="host", event_id=event_id, session_id=session_id, rounds=1,
                step_index=step if step is not None else line, ts=dt.isoformat() if dt else None,
                model=row_model, reasoning_effort=row_effort, outcome="completed", **counts,
                usage_status=status, usage_note=note, source_sha256=digest,
                generation=generation if kind == "event_msg" else None,
                counter_start=counter_start, counter_end=counter_end)
    if not active:
        raise ValueError("--user-step did not match a USER_INPUT step")
    if not detected:
        raise ValueError("could not detect transcript format")
    if progress is not None:
        progress["closed_by_next_user"] = closed
    return detected, list(entries.values())
