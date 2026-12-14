"""Opt-in metadata for local Lean commands. Never persist argv, paths or streams."""
from datetime import datetime, timezone
import hashlib
import os
import subprocess
import time
import uuid


def _digest(data):
    """Hash streams at the Python boundary (UTF-8 for text, raw for bytes)."""
    if isinstance(data, str):
        data = data.encode("utf-8", "surrogatepass")
    if isinstance(data, (bytes, bytearray, memoryview)):
        return hashlib.sha256(data).hexdigest()
    return None


def _windows_counters(process):
    """Query just the directly launched process, excluding any Lean descendants."""
    import ctypes as ct

    handle = ct.c_void_p(int(process._handle))
    kernel = ct.windll.kernel32
    counters = {}
    # FILETIME is a pair of low/high DWORDs counting 100 ns ticks.
    created, ended, system, user = (ct.c_uint64() for _ in range(4))
    if kernel.GetProcessTimes(handle, ct.byref(created), ct.byref(ended),
                              ct.byref(system), ct.byref(user)):
        counters.update(kernel_time_ns=system.value * 100, user_time_ns=user.value * 100)
    # IO_COUNTERS contains three operation counts followed by three byte counts.
    io = (ct.c_uint64 * 6)()
    if kernel.GetProcessIoCounters(handle, ct.byref(io)):
        counters.update(read_ops=io[0], write_ops=io[1], other_ops=io[2],
                        read_bytes=io[3], write_bytes=io[4], other_bytes=io[5])
    if counters:
        counters["resource_scope"] = "windows_direct_process"
    return counters


def _windows_run(command, counters, *, input=None, capture_output=False, timeout=None,
                 check=False, **kwargs):
    """Mirror subprocess.run while retaining the handle for final counters."""
    if input is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
        kwargs["stdin"] = subprocess.PIPE
    if capture_output:
        if kwargs.get("stdout") is not None or kwargs.get("stderr") is not None:
            raise ValueError("stdout and stderr arguments may not be used with capture_output.")
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    with subprocess.Popen(command, **kwargs) as proc:
        try:
            stdout, stderr = proc.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            # On Windows communicate drains the reader threads after termination.
            exc.stdout, exc.stderr = proc.communicate()
            raise
        except BaseException:
            proc.kill()
            raise
        finally:
            if proc.returncode is not None:
                try:
                    counters.update(_windows_counters(proc))
                except (AttributeError, ImportError, OSError, TypeError, ValueError):
                    # The private Popen handle may be absent on another interpreter.
                    pass
        result = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result


def measured_lean(cfg, stage, command, **kwargs):
    """Run one Lean command and append one event, including on timeout or failure."""
    if not getattr(cfg, "run_id", None):
        return subprocess.run(command, **kwargs)
    if __package__:
        from ._common import append_ledger_entry
    else:
        from _common import append_ledger_entry

    row = dict(kind="lean", run_id=cfg.run_id, event_id=uuid.uuid4().hex, stage=stage,
               outcome="error", exit_code=None, stdin_sha256=_digest(kwargs.get("input")),
               resource_scope="unavailable", user_time_ns=None, kernel_time_ns=None,
               read_ops=None, write_ops=None, other_ops=None,
               read_bytes=None, write_bytes=None, other_bytes=None)
    stdout = stderr = failure = None
    row["started_at"] = datetime.now(timezone.utc).isoformat()
    start = time.perf_counter()
    try:
        if os.name == "nt":
            result = _windows_run(command, row, **kwargs)
        else:
            # Process-wide child totals also include concurrent, unrelated jobs.
            result = subprocess.run(command, **kwargs)
        stdout, stderr = result.stdout, result.stderr
        row.update(exit_code=result.returncode, outcome="error" if result.returncode else "completed")
        return result
    except BaseException as exc:
        failure = exc
        if isinstance(exc, (subprocess.TimeoutExpired, subprocess.CalledProcessError)):
            stdout, stderr = exc.stdout, exc.stderr
            if isinstance(exc, subprocess.TimeoutExpired):
                row["outcome"] = "timeout"
            else:
                row["exit_code"] = exc.returncode
        raise
    finally:
        row["elapsed_s"] = time.perf_counter() - start
        row["ended_at"] = datetime.now(timezone.utc).isoformat()
        row.update(stdout_sha256=_digest(stdout), stderr_sha256=_digest(stderr))
        try:
            append_ledger_entry(cfg.ledger_path, row)
        except OSError:
            if failure is None:
                raise
            failure.add_note("Lean metadata could not be written.")
