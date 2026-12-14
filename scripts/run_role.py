"""Invoke a fresh escalation or independent audit and record metadata."""
import argparse
from hashlib import sha256
import json
import math
import re
import subprocess
import time
import uuid
from pathlib import Path
if __package__:
    from ._observations import counts as measured_counts
    from ._common import (add_config_args, load_config, load_env_vars, read_text, call_role_backend, role_models,
                         role_reasoning_effort, check_auditor_independence, IndependenceError,
                         append_ledger_entry, usage_fields, TOKEN_FIELDS, TRANSCRIPT_FORMATS,
                         parse_transcript_usage, load_ledger, utf8_stdout)
else:
    from _observations import counts as measured_counts
    from _common import (add_config_args, load_config, load_env_vars, read_text, call_role_backend, role_models,
                         role_reasoning_effort, check_auditor_independence, IndependenceError,
                         append_ledger_entry, usage_fields, TOKEN_FIELDS, TRANSCRIPT_FORMATS,
                         parse_transcript_usage, load_ledger, utf8_stdout)

FENCE=chr(96)*3
VERDICTS={"PASS","MINOR","CRITICAL","needs-human"}

def contributors(cfg, extra):
    people = set(extra)
    if cfg.run_id:
        for row in load_ledger(cfg.ledger_path, strict=True):
            if row["run_id"] != cfg.run_id:
                raise ValueError("mismatched run_id")
            authored = (row["kind"] in ("call", "host") and row.get("role") in ("drafter", "prover"))
            if authored or (row["kind"] == "revision" and row.get("role") != "human"):
                ids = {row.get(k) for k in ("model", "server_model", "wire_model")} - {None, ""}
                people.update(ids or {None})
    return people

def parse_verdict(text):
    pattern=re.escape(FENCE)+r"json\s*\n((?:(?!"+re.escape(FENCE)+r").)*?)\n"+re.escape(FENCE)+r"\s*$"
    match=re.search(pattern,text,re.S)
    if not match:
        raise ValueError("missing trailing fenced JSON verdict")
    verdict=json.loads(match[1])
    if not isinstance(verdict,dict) or verdict.get("verdict") not in VERDICTS or not isinstance(verdict.get("findings"),list):
        raise ValueError("invalid verdict schema")
    for finding in verdict["findings"]:
        if (not isinstance(finding,dict) or finding.get("verdict") not in VERDICTS or
                not isinstance(finding.get("card"),str) or not isinstance(finding.get("defect"),str) or
                not isinstance(finding.get("changes_statement"),bool)):
            raise ValueError("invalid finding schema")
        if finding["changes_statement"]:
            finding["verdict"]="needs-human"
            verdict["verdict"]="needs-human"
    for level in ("needs-human","CRITICAL","MINOR"):
        if any(f["verdict"]==level for f in verdict["findings"]):
            if verdict["verdict"]=="PASS" or (level=="needs-human") or (level=="CRITICAL" and verdict["verdict"]=="MINOR"):
                verdict["verdict"]=level
            break
    normalized=text[:match.start()]+FENCE+"json\n"+json.dumps(verdict,indent=2,ensure_ascii=False)+"\n"+FENCE+"\n"
    return verdict,normalized

def canary_detected(verdict,meta):
    expected_any=meta.get("expected_any")
    if isinstance(expected_any,list) and expected_any:
        any_terms=[str(term).casefold() for term in expected_any if str(term).strip()]
        if any_terms:
            return any(f["card"]==meta.get("card") and f["verdict"]!="PASS" and
                       any(term in f["defect"].casefold() for term in any_terms)
                       for f in verdict["findings"])
    expected=meta.get("expected_defect","")
    if isinstance(expected,list):
        terms=[str(term).casefold() for term in expected]
    else:
        terms=[str(expected).casefold()]
    return any(f["card"]==meta.get("card") and f["verdict"]!="PASS" and
               all(term and term in f["defect"].casefold() for term in terms)
               for f in verdict["findings"])

def main():
    utf8_stdout()
    mode = argparse.ArgumentParser(add_help=False)
    mode.add_argument("--record-only", action="store_true",
                      help="log an external event (use --record-only --help for fields)")
    record_only = mode.parse_known_args()[0].record_only
    p=argparse.ArgumentParser(description=__doc__, parents=[mode])
    add_config_args(p, runs=True)
    roles = ["orchestrator","drafter","prover","auditor","human"] if record_only else ["prover","auditor"]
    p.add_argument("--role",choices=roles,required=True)
    p.add_argument("--input",type=Path,required=not record_only)
    p.add_argument("--out",type=Path,required=not record_only)
    p.add_argument("--backend",choices=None if record_only else ["api","cli","mock"],
                   default=None)
    p.add_argument("--model")
    p.add_argument("--effort", "--reasoning-effort", dest="reasoning_effort",
                   help="reasoning effort level (e.g. low, medium, high, xhigh, ultra)")
    p.add_argument("--allow-same-auditor",action="store_true")
    p.add_argument("--contributor-model", action="append", default=[], help="additional solver or substantive editor")
    p.add_argument("--same-family", choices=["yes","no","unknown"], default="unknown")
    p.add_argument("--same-provider", choices=["yes","no","unknown"], default="unknown")
    p.add_argument("--regression",action="store_true",help="follow-up review, not a new independent verdict")
    p.add_argument("--audit-workdir", type=Path, help="empty external directory for a fresh CLI auditor")
    p.add_argument("--canary-meta",type=Path)
    p.add_argument("--card")
    p.add_argument("--cards", action="append", help="comma-separated card IDs (repeatable)")
    p.add_argument("--no-ledger",action="store_true")
    if not record_only:
        p.add_argument("--retry-of", help="earlier call event ID when repeating one measured dispatch")
    if record_only:
        if __package__:
            from ._record import add_record_args, record_run
        else:
            from _record import add_record_args, record_run
        add_record_args(p)
        p.add_argument("--stage", default=None)
        p.add_argument("--outcome", default=None)
        p.add_argument("--rounds", type=int, default=None)
        for field in ("tokens", *TOKEN_FIELDS):
            p.add_argument("--" + field.replace("_", "-"), type=int, default=None)
        p.add_argument("--elapsed-s", type=float, default=None)
        p.add_argument("--independence")
        p.add_argument("--module")
        p.add_argument("--target")
        p.add_argument("--from-transcript", type=Path,
                       help="extract token usage from a host JSONL transcript file")
        p.add_argument("--transcript-format", choices=TRANSCRIPT_FORMATS, default="auto",
                       help="transcript schema (default: auto)")
        p.add_argument("--since",
                       help="lower ISO-8601/UTC timestamp bound for --from-transcript (exclusive by default)")
        p.add_argument("--inclusive-since", action="store_true",
                       help="make --since inclusive when reading a transcript")
        p.add_argument("--until",
                       help="upper ISO-8601/UTC timestamp bound for --from-transcript (inclusive)")
        p.add_argument("--max-step-gap", type=float, default=20.0,
                       help="cap per-step gap in seconds for transcript active time estimate (default: 20)")
        p.add_argument("--dry-run", action="store_true",
                       help="print record payload(s) as JSON without writing to the ledger")
    a=p.parse_args()
    attribution = {"card": a.card}
    if a.cards:
        cards = list(dict.fromkeys(item.strip() for group in a.cards for item in group.split(",")
                                   if item.strip()))
        if not cards:
            p.error("--cards requires at least one card ID")
        attribution["cards"] = cards
        if len(cards) == 1 and not a.card:
            attribution["card"] = cards[0]
    if a.run_id and a.no_ledger:
        p.error("--no-ledger cannot be combined with --run-id")
    cfg=load_config(a.config,a.root,a.run_id)
    if record_only:
        if a.no_ledger:
            p.error("--record-only requires ledger logging")
        if a.run_id or any(getattr(a, key) is not None for key in a.run_fields):
            if not a.run_id:
                p.error("run observation flags require --run-id")
            try:
                return record_run(cfg, a, attribution)
            except (OSError, ValueError) as exc:
                p.error(str(exc))
        if a.from_transcript is not None:
            manual_usage = [k for k in ("rounds", "tokens", *TOKEN_FIELDS) if getattr(a, k) is not None]
            if manual_usage:
                p.error("--from-transcript cannot be combined with manual count flags: " +
                        ", ".join("--" + k.replace("_", "-") for k in manual_usage))
            if not math.isfinite(a.max_step_gap) or a.max_step_gap < 0:
                p.error("--max-step-gap must be finite and nonnegative")
            if a.elapsed_s is not None and (not math.isfinite(a.elapsed_s) or a.elapsed_s < 0):
                p.error("--elapsed-s must be finite and nonnegative")
            try:
                detected_fmt, buckets = parse_transcript_usage(
                    a.from_transcript, fmt=a.transcript_format, since=a.since, until=a.until,
                    inclusive_since=a.inclusive_since, max_step_gap=a.max_step_gap)
            except (OSError, ValueError) as exc:
                p.error(str(exc))
            if not buckets:
                p.error("no matching transcript usage entries found in the specified window")
            if a.elapsed_s is not None and len(buckets) > 1:
                p.error("--elapsed-s override requires a single (model, effort) bucket in the transcript window")
            backend = a.backend or detected_fmt
            stage = a.stage or ("orchestration" if a.role == "orchestrator" else "external")
            outcome = a.outcome or "completed"
            entries = []
            for bucket in buckets:
                entry = dict(
                    attribution,
                    rounds=bucket["rounds"],
                    tokens=bucket["tokens"],
                    prompt_tokens=bucket["prompt_tokens"],
                    completion_tokens=bucket["completion_tokens"],
                    cached_tokens=bucket["cached_tokens"],
                    reasoning_tokens=bucket["reasoning_tokens"],
                    role=a.role, stage=stage, outcome=outcome, backend=backend,
                    model=a.model or bucket["model"],
                    reasoning_effort=a.reasoning_effort if a.reasoning_effort is not None else bucket["reasoning_effort"],
                    elapsed_s=a.elapsed_s if a.elapsed_s is not None else bucket["elapsed_s"],
                    independence=a.independence, module=a.module, target=a.target,
                )
                labels = [v for v in entry.values() if isinstance(v, str)] + attribution.get("cards", [])
                if any(not label.isprintable() for label in labels):
                    p.error("metadata labels must be single-line printable identifiers")
                entries.append(entry)
            if a.dry_run:
                print(json.dumps(entries, indent=2, ensure_ascii=False))
                return 0
            for entry in entries:
                append_ledger_entry(cfg.ledger_path, entry)
            print(f"Recorded {len(entries)} {a.role} event(s) from {detected_fmt} transcript.")
            return 0
        counts = {key: (1 if key == "rounds" else 0) if getattr(a, key) is None else getattr(a, key)
                  for key in ("rounds", "tokens", *TOKEN_FIELDS)}
        elapsed_s = 0.0 if a.elapsed_s is None else a.elapsed_s
        if min(counts.values()) < 0 or not math.isfinite(elapsed_s) or elapsed_s < 0:
            p.error("counts and elapsed time must be finite and nonnegative")
        entry = dict(attribution, **counts, role=a.role, stage=a.stage or "external",
                     outcome=a.outcome or "recorded", backend=a.backend or "external",
                     model=a.model, reasoning_effort=a.reasoning_effort,
                     elapsed_s=elapsed_s, independence=a.independence, module=a.module, target=a.target)
        if all(getattr(a, key) is None for key in ("tokens", *TOKEN_FIELDS)):
            entry["usage_status"] = "unknown"
        labels = [v for v in entry.values() if isinstance(v, str)] + attribution.get("cards", [])
        if any(not label.isprintable() for label in labels):
            p.error("metadata labels must be single-line printable identifiers")
        if a.dry_run:
            print(json.dumps(entry, indent=2, ensure_ascii=False))
            return 0
        append_ledger_entry(cfg.ledger_path, entry)
        print(f"Recorded {a.role} event.")
        return 0
    role=getattr(cfg.roles,a.role)
    if a.model:
        role.model=a.model
        if a.role=="prover":
            role.models=list(dict.fromkeys([a.model,*role_models(role)]))
    if a.role == "auditor":
        def review_identity(ids):
            people = contributors(cfg, a.contributor_model)
            status = check_auditor_independence(cfg, a.allow_same_auditor, people, ids)
            # A shared legacy ledger cannot establish who worked on this run.
            return "unknown" if not people and status == "independent" else status
        try:
            if any(not name.strip() for name in a.contributor_model):
                p.error("empty contributor identifier")
            independence = review_identity([a.model] if a.model else ())
        except (IndependenceError, ValueError) as exc:
            p.error(str(exc))
    backend=a.backend or role.backend
    if a.audit_workdir:
        directory=a.audit_workdir.resolve()
        if (a.role!="auditor" or backend!="cli" or not directory.is_dir() or any(directory.iterdir())
                or directory.is_relative_to(cfg.root_dir) or directory.is_relative_to(cfg.lean_dir)
                or any(arg.split("=",1)[0] in {"--cd","-C","--add-dir","--cwd"} for arg in getattr(role,"argv",[]))):
            p.error("--audit-workdir needs an empty directory outside the project and a CLI auditor without path overrides")
        cfg.audit_workdir=directory
    try:
        effort=role_reasoning_effort(role,backend=backend,requested=a.reasoning_effort)
    except ValueError as exc:
        p.error(str(exc))
    extra_params={"reasoning_effort": a.reasoning_effort} if (a.reasoning_effort and backend in ("api", "cli")) else None
    models=[a.model] if a.model else role_models(role)
    if not models:
        p.error("role has no configured model")
    if a.retry_of is not None:
        if not cfg.run_id or len(models) != 1:
            p.error("--retry-of requires one model and a --run-id")
        if not any(r.get("run_id")==cfg.run_id and r.get("kind")=="call" and r.get("role")==a.role
                   and r.get("event_id")==a.retry_of for r in load_ledger(cfg.ledger_path, strict=True)):
            p.error("--retry-of must name an earlier call for this role")
    contents=read_text(a.input)
    if a.role=="auditor":
        if a.out.exists():
            p.error("choose a new verdict output path to preserve the first decision")
        attribution.update(input_sha256=sha256(contents.encode()).hexdigest(), permissions_verified=None,
                           same_family=a.same_family, same_provider=a.same_provider,
                           review_mode="regression" if a.regression or a.retry_of else "first")
    def invoke(model, prompt, stage, result_id):
        return call_role_backend(cfg,a.role,prompt,backend=backend,model=model,params=extra_params,
                                 observation=dict(attribution,stage=stage,parent_id=result_id,retry_of=a.retry_of))
    def log(model,outcome,stage,started,usage=None):
        fields=dict(attribution,role=a.role,model=model,reasoning_effort=effort,backend=backend,
                    stage=stage,outcome=outcome,rounds=1)
        if cfg.run_id:
            fields.update(kind="result",run_id=cfg.run_id,event_id=result_id if stage!="canary" else uuid.uuid4().hex)
        else:
            fields.update(elapsed_s=round(time.monotonic()-started,3),
                          **(usage_fields({}) if stage=="canary" else measured_counts(usage)))
        if a.role=="auditor":
            fields["independence"]=independence
        append_ledger_entry(cfg.ledger_path,fields,not a.no_ledger)
    if a.role=="auditor":
        if backend=="cli" and any(arg in {"--dangerously-bypass-approvals-and-sandbox","--yolo",
                                          "workspace-write","danger-full-access","--full-auto"}
                                  or arg.endswith(("=workspace-write","=danger-full-access"))
                                  for arg in getattr(role,"argv",[])):
            p.error("auditor CLI cannot request write access")
        if backend=="cli" and any(arg in {"resume","--resume","--continue"} for arg in getattr(role,"argv",[])):
            p.error("a fresh auditor session is required")
        if backend=="cli" and not any(
            arg in {"--read-only","read-only","readonly"} or arg.endswith("=read-only")
            for arg in getattr(role,"argv",[])
        ):
            p.error("auditor CLI argv must explicitly request its read-only mode")
        prompt="Fresh independent auditor review. Read-only: do not edit files, use tools, or change statements.\n\n"+contents
        model=models[0]
        started = time.monotonic()
        result_id=uuid.uuid4().hex
        try:
            response,usage=invoke(model,prompt,"audit",result_id)
        except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
            log(model,"timeout" if isinstance(exc,(subprocess.TimeoutExpired,TimeoutError)) else "error","audit",started)
            p.error(f"auditor backend failed ({type(exc).__name__})")
        try:
            verdict,response=parse_verdict(response)
            if verdict["verdict"]=="PASS" and "## Incomplete audit evidence" in contents:
                raise ValueError("cannot accept PASS with incomplete audit evidence")
            if cfg.run_id:
                rows=load_ledger(cfg.ledger_path,strict=True)
                ids={r.get(k) for r in rows if r.get("kind")=="call" and r.get("parent_id")==result_id
                     for k in ("server_model","wire_model")} - {None,""}
                independence=review_identity(ids | {model})
        except (ValueError,TypeError,IndependenceError) as exc:
            log(model,"invalid","audit",started,usage)
            p.error(str(exc))
        header=(f"---\nrole: auditor\nindependence: {independence}\n"
                f"review_mode: {attribution['review_mode']}\npermissions_verified: unknown\n"
                f"same_family: {a.same_family}\nsame_provider: {a.same_provider}\n"
                f"input_sha256: {attribution['input_sha256']}\n---\n\n")
        with a.out.open("x", encoding="utf-8") as f:
            f.write(header+response)
        log(model,verdict["verdict"],"audit",started,usage)
        if a.canary_meta:
            started = time.monotonic()
            hit = canary_detected(verdict,json.loads(read_text(a.canary_meta)))
            log(model,"detected" if hit else "missed","canary",started)
            if not hit:
                print("WARNING: injected defect was missed.")
                return 1
        if independence == "unknown":
            print("Diagnostic only: supply all solver/editor IDs with --contributor-model or use recorded run identities.")
        print(f"Audit verdict: {verdict['verdict']} ({independence})")
        return 0
    prompt=("Proof escalation. Provide candidate proof tactics or a patch, preserving the statement. "
            "Do not modify host files; return your proposal for local verification.\n\n"+contents)
    attempts=[]
    for model in models:
        started = time.monotonic()
        result_id=uuid.uuid4().hex
        try:
            answer,usage=invoke(model,prompt,"escalation",result_id)
        except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
            log(model,"timeout" if isinstance(exc,(subprocess.TimeoutExpired,TimeoutError)) else "error","escalation",started)
            if cfg.run_id and isinstance(exc,ValueError):
                p.error(str(exc))
            continue
        log(model,"candidate" if answer.strip() else "empty","escalation",started,usage)
        if answer.strip():
            attempts.append(f"## Candidate {len(attempts)+1}\n\n"+answer)
    a.out.write_text("\n\n".join(attempts)+"\n",encoding="utf-8")
    if not attempts:
        print("No escalation candidate returned.")
        return 1
    print(f"Wrote {len(attempts)} candidate(s); local Lean verification required.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
