"""Invoke a fresh escalation or independent audit and record metadata."""
import argparse
import json
import re
import time
from pathlib import Path
if __package__:
    from ._common import (add_config_args, load_config, load_env_vars, read_text, call_role_backend, role_models,
                         check_auditor_independence, IndependenceError, append_ledger_entry, utf8_stdout)
else:
    from _common import (add_config_args, load_config, load_env_vars, read_text, call_role_backend, role_models,
                         check_auditor_independence, IndependenceError, append_ledger_entry, utf8_stdout)

FENCE=chr(96)*3
VERDICTS={"PASS","MINOR","CRITICAL","needs-human"}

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
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p)
    p.add_argument("--role",choices=["prover","auditor"],required=True)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--backend",choices=["api","cli","mock"])
    p.add_argument("--model")
    p.add_argument("--allow-same-auditor",action="store_true")
    p.add_argument("--canary-meta",type=Path)
    p.add_argument("--card")
    p.add_argument("--no-ledger",action="store_true")
    a=p.parse_args()
    cfg=load_config(a.config,a.root)
    role=getattr(cfg.roles,a.role)
    if a.model:
        role.model=a.model
        if a.role=="prover":
            role.models=list(dict.fromkeys([a.model,*role_models(role)]))
    try:
        independence=check_auditor_independence(cfg,a.allow_same_auditor)
    except IndependenceError as exc:
        p.error(str(exc))
    backend=a.backend or role.backend
    models=[a.model] if a.model else role_models(role)
    if not models:
        p.error("role has no configured model")
    contents=read_text(a.input)
    started=time.monotonic()
    def log(model,outcome,stage,usage=None,rounds=1):
        fields=dict(card=a.card,role=a.role,model=model,backend=backend,stage=stage,
                    outcome=outcome,rounds=rounds,tokens=(usage or {}).get("total_tokens",0),
                    elapsed_s=round(time.monotonic()-started,3))
        if a.role=="auditor":
            fields["independence"]=independence
        append_ledger_entry(cfg.ledger_path,fields,not a.no_ledger)
    if a.role=="auditor":
        if backend=="cli" and not any(
            arg in {"--read-only","read-only","readonly"} or arg.endswith("=read-only")
            for arg in getattr(role,"argv",[])
        ):
            p.error("auditor CLI argv must explicitly request its read-only mode")
        prompt="Fresh independent auditor review. Read-only: do not edit files, use tools, or change statements.\n\n"+contents
        model=models[0]
        try:
            response,usage=call_role_backend(cfg,a.role,prompt,backend=backend,model=model)
        except (OSError,RuntimeError,ValueError) as exc:
            log(model,"error","audit")
            p.error(f"auditor backend failed ({type(exc).__name__})")
        try:
            verdict,response=parse_verdict(response)
        except (ValueError,TypeError) as exc:
            log(model,"invalid","audit",usage)
            p.error(str(exc))
        header=f"---\nrole: auditor\nindependence: {independence}\n---\n\n"
        a.out.write_text(header+response,encoding="utf-8")
        log(model,verdict["verdict"],"audit",usage)
        if a.canary_meta:
            hit=canary_detected(verdict,json.loads(read_text(a.canary_meta)))
            log(model,"detected" if hit else "missed","canary")
            if not hit:
                print("WARNING: injected defect was missed.")
                return 1
        print(f"Audit verdict: {verdict['verdict']} ({independence})")
        return 0
    prompt=("Proof escalation. Provide candidate proof tactics or a patch, preserving the statement. "
            "Do not modify host files; return your proposal for local verification.\n\n"+contents)
    attempts=[]
    for model in models:
        try:
            answer,usage=call_role_backend(cfg,a.role,prompt,backend=backend,model=model)
        except (OSError,RuntimeError,ValueError):
            log(model,"error","escalation")
            continue
        log(model,"candidate" if answer.strip() else "empty","escalation",usage)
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
