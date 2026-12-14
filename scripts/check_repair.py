"""Replay a trusted local repair or inspect names under a supplied Lean header."""
import argparse
import difflib
import json
import re
import subprocess
from pathlib import Path
if __package__:
    from ._common import add_config_args, load_config, find_lake, read_text, run_lean, utf8_stdout
    from ._attempts import fingerprint
    from .lean_worker import check_forbidden
else:
    from _common import add_config_args, load_config, find_lake, read_text, run_lean, utf8_stdout
    from _attempts import fingerprint
    from lean_worker import check_forbidden


def probe(header, names):
    if not names or any(not re.fullmatch(r"[^\W\d][\w']*", s) for s in names):
        raise ValueError("supply short Lean names")
    return header.rstrip() + "\n" + f"""run_cmd do
  for s in {json.dumps(sorted(set(names)), ensure_ascii=False)} do
    let hits ← Lean.resolveGlobalName s.toName
    for (n, fields) in hits do
      if fields.isEmpty then
        let info ← Lean.getConstInfo n
        Lean.logInfo m!"RESOLVE {{s}} {{n}} : {{info.type}}"
  Lean.logInfo "RESOLVE_DONE"
"""


def parts(text, span):
    lines = text.splitlines(True)
    if not re.fullmatch(r"\d+:\d+", span):
        raise ValueError("expected inclusive line range FIRST:LAST")
    start, end = map(int, span.split(":"))
    if not 1 <= start <= end <= len(lines):
        raise ValueError("invalid line range")
    return tuple("".join(block) for block in (lines[:start-1], lines[start-1:end], lines[end:]))


def replay(parent, child, reference, check):
    def transplant(outside, inside):
        return outside[0] + inside[1] + outside[2]
    p, c, r = map("".join, (parent, child, reference))
    if (parent[0], parent[2]) != (reference[0], reference[2]):
        raise ValueError("reference may only repair the selected parent span")
    variants = dict(parent=p, reference=r, target=transplant(reference, child),
                    outside=transplant(child, reference), whole=c)
    cache, runs = {}, {}
    for key, text in variants.items():
        if text not in cache:
            cache[text] = check(text)
        runs[key] = dict(cache[text], sha256=fingerprint(text))
    status = {k: v["passed"] for k, v in runs.items()}
    isolated = status["parent"] is False and status["reference"] is True
    repaired = status["target"] if isolated else None
    damage = not status["outside"] if isolated and status["outside"] is not None else None
    # Interaction between the two edits is not attributable to one edit.
    if (status["whole"] is False and repaired is True and damage is False) or (
            status["whole"] is True and (repaired is False or damage is True)):
        repaired = damage = None
    return dict(target_fixed=repaired, new_outside_failure=damage, whole_passed=status["whole"],
                mathematical_review="pending", variants=runs,
                diff="".join(difflib.unified_diff(p.splitlines(True), c.splitlines(True),
                                                  fromfile="parent", tofile="child")))


def main():
    utf8_stdout()
    p = argparse.ArgumentParser(description=__doc__)
    add_config_args(p, runs=True)
    p.add_argument("--lake")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--header", type=Path, help="trusted imports, namespaces and open commands")
    p.add_argument("--names", nargs="+")
    for field in ("parent", "child", "reference"):
        p.add_argument("--"+field, type=Path)
        p.add_argument("--"+field+"-lines")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    cfg = load_config(a.config, a.root, a.run_id)
    lake = find_lake(cfg, a.lake)
    if not lake or a.timeout < 1:
        p.error("Lake and positive timeout required")

    def check(text, *, generated=False):
        try:
            run = run_lean(lake, cfg.lean_dir, text, timeout=a.timeout, cfg=cfg, stage="repair")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return dict(passed=None, log=type(exc).__name__)
        log = run.stdout + run.stderr
        result = True if not run.returncode else (False if "error:" in log else None)
        if (not generated and check_forbidden(text, [*cfg.policy.forbidden, "sorry", "admit"])) or re.search(
                r"declaration uses .sorry|unknown module prefix|object file .* does not exist", log):
            result = None
        return dict(passed=result, log=log, exit_code=run.returncode)

    try:
        if a.header or a.names:
            if not a.header or not a.names:
                p.error("supply --header with --names")
            header = read_text(a.header)
            if check_forbidden(header, cfg.policy.forbidden):
                p.error("header violates project policy")
            run = check(probe(header, a.names), generated=True)
            print(run["log"])
            return 0 if run["passed"] and "RESOLVE_DONE" in run["log"] else 1
        blocks = []
        spans = {}
        for key in ("parent", "child", "reference"):
            path, span = getattr(a, key), getattr(a, key+"_lines")
            if not path or not span:
                p.error("supply all three files and line ranges")
            blocks.append(parts(read_text(path), span))
            spans[key] = span
        if not a.out or a.out.exists():
            p.error("choose a new --out path")
        report = replay(*blocks, check)
        with a.out.open("x", encoding="utf-8") as f:
            json.dump(dict(report, spans=spans), f, ensure_ascii=False, indent=2)
        print(json.dumps({k: report[k] for k in ("target_fixed", "new_outside_failure", "whole_passed")}))
        return 0 if report["whole_passed"] and report["target_fixed"] and report["new_outside_failure"] is False else 1
    except (OSError, ValueError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
