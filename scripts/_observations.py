"""Opt-in, per-attempt measurements. Never persist model text, argv, or raw logs."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import time
import uuid


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    if data is None:
        return None
    return sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def counts(usage, *, final=True):
    """Input includes cache reads and output includes reasoning. Missing is distinct from zero."""
    usage = usage if isinstance(usage, dict) else {}

    def read(*keys, nested=None):
        alt = {"prompt_tokens_details": "input_tokens_details",
               "completion_tokens_details": "output_tokens_details"}.get(nested)
        for source in (usage, usage.get(nested), usage.get(alt)):
            if isinstance(source, dict):
                for key in keys:
                    n = source.get(key)
                    if type(n) is int and n >= 0:
                        return n

    inp, out = read("prompt_tokens", "input_tokens"), read("completion_tokens", "output_tokens")
    cached = read("cached_tokens", "cached_input_tokens", nested="prompt_tokens_details")
    writes = read("cache_write_input_tokens", "cache_write_tokens", nested="prompt_tokens_details")
    details = usage.get("cache_write_details") or usage.get("cache_write_input_tokens_details")
    if not isinstance(details, dict):
        details = {}
    def ttl(key):
        n = read(key, nested="prompt_tokens_details")
        v = n if n is not None else details.get(key)
        return v if type(v) is int and v >= 0 else None
    reasoning = read("reasoning_tokens", "reasoning_output_tokens", nested="completion_tokens_details")
    total = read("total_tokens", "tokens")
    status, note = "known", None
    if inp is not None and out is not None:
        if total is not None and total != inp + out:
            note = "reported_total_differs"
        total = inp + out
    elif total is None:
        total = inp if inp is not None else out
        status = "unknown" if total is None else "partial"
        note = "no_usage" if total is None else "missing_component"
    if not final:
        status, note = ("partial" if total is not None else "unknown"), "truncated"
    return dict(tokens=total, prompt_tokens=inp, completion_tokens=out, cached_tokens=cached,
                cache_write_tokens=writes, ttl_30m_tokens=ttl("ttl_30m_tokens"), ttl_12h_tokens=ttl("ttl_12h_tokens"),
                reasoning_tokens=reasoning, usage_status=status, usage_note=note)


def codex_reply(data):
    """Decode a single fresh exec stream. Transient errors may precede a valid completion."""
    fingerprint = digest(data)
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig", errors="replace")
    text, thread, final, warnings = "", None, None, 0
    for line in (data or "").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            warnings += 1
            continue
        if not isinstance(obj, dict):
            continue
        kind = obj.get("type")
        if kind == "thread.started":
            new = obj.get("thread_id")
            if thread and thread != new:
                raise ValueError("mixed Codex threads")
            thread = new
        elif kind == "item.completed" and isinstance(obj.get("item"), dict):
            item = obj["item"]
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                text = item["text"]
            elif item.get("type") == "error":
                warnings += 1
        elif kind == "error":
            warnings += 1
        elif kind == "turn.completed":
            if final is not None and final != obj:
                raise ValueError("expected one Codex turn per attempt")
            final = obj
    usage = (final or {}).get("usage")
    meta = dict(session_id=thread, source_sha256=fingerprint, warning_count=warnings,
                server_model=(final or {}).get("model"), server_effort=(final or {}).get("reasoning_effort"))
    return text, usage if isinstance(usage, dict) else {}, meta, final is not None


def codex_command(command, model):
    """Enable JSON only for a recognized Codex exec command in an isolated run."""
    if (len(command) < 2 or Path(command[0]).name.lower() not in {"codex", "codex.exe", "codex.cmd"}
            or command[1] != "exec"):
        return None
    flags = command[2:command.index("--") if "--" in command else None]
    if flags and flags[0] == "resume":
        raise ValueError("record a resumed session using bounded transcript usage")
    models = [flags[i+1] for i, flag in enumerate(flags[:-1]) if flag in ("-m", "--model")]
    models += [flag.split("=", 1)[1] for flag in flags if flag.startswith("--model=")]
    if models != [model]:
        raise ValueError("measured Codex exec requires one matching --model or -m")
    return command if "--json" in flags else [*command[:2], "--json", *command[2:]]


def measured_call(cfg, role, backend, model, effort, context, dispatch):
    if __package__:
        from ._common import append_ledger_entry
    else:
        from _common import append_ledger_entry
    row = dict(kind="call", run_id=cfg.run_id, event_id=uuid.uuid4().hex, role=role, backend=backend,
               model=model, reasoning_effort=effort, server_model=None, server_effort=None,
               started_at=utc_now(), rounds=1, outcome="error")
    row.update(context or {})
    usage = {}
    started = time.monotonic()
    try:
        answer, usage = dispatch(row)
        row["outcome"] = "completed"
        return answer, usage
    except (subprocess.TimeoutExpired, TimeoutError):
        row["outcome"] = "timeout"
        raise
    except KeyboardInterrupt:
        row["outcome"] = "cancelled"
        raise
    finally:
        row.update(ended_at=utc_now(), elapsed_s=round(time.monotonic() - started, 6))
        row["ts"] = row["ended_at"]
        row.update(counts(row.pop("_usage", usage), final=row["outcome"] == "completed"))
        if backend == "mock":
            row.update(counts({}), usage_status="n/a", usage_note="mock")
        append_ledger_entry(cfg.ledger_path, row)


def cli_call(command, options, model, row):
    stream = codex_command(command, model) if row is not None else None
    if stream:
        row.update(backend="codex-exec", wire_model=model)
    try:
        proc = subprocess.run(stream or command, **options)
    except subprocess.TimeoutExpired as exc:
        if stream:
            _, partial, meta, _ = codex_reply(exc.stdout)
            row.update(meta, _usage=partial, stderr_sha256=digest(exc.stderr))
        raise
    if row is not None:
        row.update(exit_code=proc.returncode, stdout_sha256=digest(proc.stdout),
                   stderr_sha256=digest(proc.stderr))
    answer, usage = proc.stdout, {}
    if stream:
        answer, usage, meta, complete = codex_reply(proc.stdout)
        row.update(meta, _usage=usage)
        if not complete:
            raise RuntimeError("CLI returned no completed turn")
    if proc.returncode:
        raise RuntimeError(f"CLI backend failed (exit {proc.returncode})")
    return answer, usage
