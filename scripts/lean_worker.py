"""Generate and locally validate Lean skeletons and candidate tactics."""
from __future__ import annotations
import argparse
import concurrent.futures
import re
from hashlib import sha256
import math
import subprocess
import textwrap
import time
import uuid
from collections import Counter
from pathlib import Path
if __package__:
    from ._attempts import Attempts, failure
    from ._common import (add_config_args, load_config, set_lean_dir, find_lake, read_lean_toolchain,
                         read_text, strip_lean_comments, DECL_RE, run_lean, call_role_backend, usage_fields,
                         role_models, role_reasoning_effort, load_env_vars, append_ledger_entry,
                         search_mathlib_signatures, extract_source_signatures, resolve_card, parse_card,
                         describe_backend_error, utf8_stdout)
else:
    from _attempts import Attempts, failure
    from _common import (add_config_args, load_config, set_lean_dir, find_lake, read_lean_toolchain,
                         read_text, strip_lean_comments, DECL_RE, run_lean, call_role_backend, usage_fields,
                         role_models, role_reasoning_effort, load_env_vars, append_ledger_entry,
                         search_mathlib_signatures, extract_source_signatures, resolve_card, parse_card,
                         describe_backend_error, utf8_stdout)

FENCE = chr(96)*3

def check_forbidden(code, forbidden_list, allow_sorry=False):
    """Return matching forbidden tokens; an empty list indicates no lexical match.

    This is a policy lint, not a sandbox or a full Lean parser.
    """
    cleaned=strip_lean_comments(code, mask_strings=True)
    found=[]
    tokens=list(forbidden_list)
    if "sorry" in tokens and "sorryAx" not in tokens:
        tokens.append("sorryAx")
    for token in tokens:
        if not token or (token=="sorry" and allow_sorry):
            continue
        prefix=r"(?<![\w'])" if token[0].isalnum() or token[0]=="_" else ""
        suffix=r"(?![\w'])" if token[-1].isalnum() or token[-1]=="_" else ""
        if re.search(prefix+re.escape(token)+suffix,cleaned):
            found.append(token)
    return found

def _dedent_block(raw):
    lines=[line.rstrip() for line in raw.replace("\r\n","\n").replace("\r","\n").split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return textwrap.dedent("\n".join(lines))

def code_block(text):
    match=re.search(re.escape(FENCE)+r"(?:lean|lean4)?[ \t]*\r?\n(.*?)\r?\n?[ \t]*"+re.escape(FENCE),text,re.S|re.I)
    return _dedent_block(match[1] if match else text)

def tactics_from(text):
    code=code_block(text)
    if code=="by":
        return ""
    if m:=re.match(r"by[ \t]*\n(.*)",code,re.S):
        return _dedent_block(m[1])
    if m:=re.match(r"by([ \t]+)(.*)",code,re.S):
        col=m.end(1)
        body=m[2]
        if "\n" not in body:
            return body.strip()
        first,rest=body.split("\n",1)
        nonempty=[line for line in rest.split("\n") if line.strip()]
        if nonempty:
            min_indent=min(len(line)-len(line.lstrip()) for line in nonempty)
            if min_indent>=col:
                return _dedent_block((" "*col)+first+"\n"+rest)
            return first.strip()+"\n"+_dedent_block(rest)
        return first.strip()
    return code

def find_sorry_targets(code):
    """Locate standalone or trailing tactic placeholders, with declaration names."""
    masked=strip_lean_comments(code)
    name="<unknown>"
    targets=[]
    for i,line in enumerate(masked.splitlines()):
        if m:=DECL_RE.match(line):
            name=m[2]
        m=re.search(r"(?<![\w'])sorry(?![\w'])\s*$",line)
        if m:
            prefix=line[:m.start()]
            if not prefix.strip() or re.search(r"\bby\s*$",prefix):
                targets.append((i,name,m.start()))
    return targets

def splice_sorry(code,target,tactics):
    i,_,col=target
    lines=code.splitlines()
    prefix=lines[i][:col]
    indentation=len(prefix)-len(prefix.lstrip())
    pad=" "* (indentation+2 if prefix.strip() else col)
    body=[pad+l if l.strip() else "" for l in tactics.splitlines()]
    if prefix.strip():
        body.insert(0,prefix.rstrip())
    lines[i:i+1]=body
    return "\n".join(lines)+"\n"

def local_check(code,lake,cfg):
    # One worker invocation owns one isolated project with fixed imports.
    key = sha256(code.encode()).digest()
    cache = vars(cfg).setdefault("_checks", {})
    if key in cache:
        return cache[key]
    try:
        result=run_lean(lake,cfg.lean_dir,code,cfg=cfg,stage="candidate")
        raw=(result.stdout+"\n"+result.stderr).strip()
        short="\n".join(line for line in raw.splitlines() if not re.search(r"uses\s+['\x60]sorry",line))[:6000]
        outcome = (result.returncode == 0, short, raw)
        if outcome[0] or (result.returncode == 1 and "<stdin>:" in raw and "error:" in raw
                          and not re.search(r"timed out|timeout|missing data|unknown module|object file|out of memory",raw,re.I)):
            cache[key] = outcome
        return outcome
    except (OSError,RuntimeError,TimeoutError) as exc:
        return False,str(exc),""
    except subprocess.TimeoutExpired:
        return False,"Lean check timed out",""

def prescreen_and_goal(code,target,lake,cfg,enabled=True):
    alternatives="first\n  | (rfl; done)\n  | (simp; done)\n  | (simp_all; done)\n  | (omega; done)"
    probe="trace_state\n"+(alternatives if enabled else "sorry")
    ok,_,raw=local_check(splice_sorry(code,target,probe),lake,cfg)
    if enabled and ok:
        return alternatives,""
    raw="\n".join(l for l in raw.splitlines() if not re.search(r"uses\s+['\x60]sorry",l))
    return None,raw[:4000]

def fold_context(code,target):
    line=target[0]
    lines=code.splitlines()
    lines[line]+=" -- TARGET"
    if len(lines)<=220:
        return "\n".join(lines)
    start=line
    while start>0 and not DECL_RE.match(lines[start]):
        start-=1
    out=[]
    i=0
    while i<min(len(lines),line+10):
        m=DECL_RE.match(lines[i])
        if i<start and m and m[1] in {"lemma","theorem"}:
            j=i
            while j<start and ":=" not in lines[j] and (j==i or not DECL_RE.match(lines[j])):
                j+=1
            if j<start and ":=" in lines[j]:
                out.extend(lines[i:j])
                out.append(lines[j].split(":=",1)[0]+":= by sorry -- [proof folded]")
                i=j+1
                while i<start and (not lines[i].strip() or lines[i].startswith((" ","\t"))):
                    i+=1
                continue
        out.append(lines[i])
        i+=1
    return "\n".join(out)

def lookup_symbols(errors,cfg):
    names=[]
    for pattern in (r"unknown (?:identifier|constant|namespace) ['\x60]([^'\x60]+)",
                    r"Invalid field ['\x60]([^'\x60]+)"):
        names.extend(m.split(".")[-1] for m in re.findall(pattern,errors,re.I))
    names=list(dict.fromkeys(names))[:4]
    found=search_mathlib_signatures(names,cfg.lean_dir,4)
    if names:
        for path in sorted(cfg.lean_lib_dir.rglob("*.lean")):
            for sig in extract_source_signatures(path,max_decls=100000):
                if any(re.search(r"(?<!\w)"+re.escape(n)+r"(?!\w)",sig) for n in names):
                    found.append(sig)
                if len(found)>=24:
                    return "\n".join(found)
    return "\n".join(found)

def conventions(cfg):
    style=("Use module, public import, and @[expose] public section."
           if cfg.lean.module_system else "Use ordinary import declarations; no module header.")
    return (f"Lean version: {read_lean_toolchain(cfg.lean_dir)}\n"
            f"Module system: {str(cfg.lean.module_system).lower()}\n{style}\n"
            "Preserve the mathematical statement and all assumptions. Return code only; "
            "do not execute external commands or edit files.\n"
            f"Forbidden tokens: {', '.join(cfg.policy.forbidden)}.\n")

def draft(args,cfg,lake,call,log,spec,hints):
    started = time.monotonic()
    prompt=("Mode: draft\n"+conventions(cfg)+
            "Generate a complete minimal Lean file; unfinished proofs may use sorry. "
            "Do not introduce axioms or change the specification.\n\nSpecification:\n"+spec+
            "\n\nLocal hints:\n"+hints)
    used = Counter()
    code=""
    trace=args.trace
    last=None
    errors="No draft"
    rounds=0
    for attempt in range(1,args.max_fix_rounds+2):
        ids=trace.reserve(1)
        if not ids:
            errors+="\nBudget exhausted"
            break
        request=ids[0]
        rounds=attempt
        response,usage=call(prompt, stage="draft", attempt=attempt, event_id=request, retry_of=last)
        parent=code or None
        raw=""
        used.update(usage_fields(usage))
        code=code_block(response)
        if code:
            code+="\n"
        forbidden=check_forbidden(code,cfg.policy.forbidden,allow_sorry=True)
        if not code:
            errors="Empty response"
        elif forbidden:
            errors="Forbidden tokens: "+", ".join(forbidden)
        elif len(code.splitlines())>cfg.lean.max_module_lines:
            errors=f"Module exceeds {cfg.lean.max_module_lines} lines"
        else:
            ok,errors,raw=local_check(code,lake,cfg)
            if ok:
                trace.save(request,"draft",None,code,parent,last,status="passed",diagnostic=raw)
                log("draft","passed",started=started,rounds=attempt,usage=used)
                return code,True
        trace.save(request,"draft",None,code or None,parent,last,status="failed" if code else "empty",
                   diagnostic=raw or errors)
        if code:
            last=request
        else:
            code=parent or ""
            if last:
                errors=previous_errors
        previous_errors=errors
        print(f"Draft attempt {attempt}: rejected")
        prompt=("Mode: draft\n"+conventions(cfg)+"Repair the entire file, preserving statements.\n"
                "Specification:\n"+spec+"\nPrevious code:\n"+code+"\nErrors:\n"+errors+
                "\nLocal symbol hints:\n"+lookup_symbols(errors,cfg)+"\n"+hints)
    trace.export("## Draft\n"+failure(last,code,errors))
    log("draft","failed",started=started,rounds=rounds,usage=used)
    return code,False

def fill(args,cfg,lake,call,log,code,hints):
    trace=args.trace
    if check_forbidden(code,cfg.policy.forbidden,allow_sorry=True):
        baseline,errors,raw=False,"Input file contains forbidden tokens.",""
    else:
        baseline,errors,raw=local_check(code,lake,cfg)
    if not baseline:
        request=uuid.uuid4().hex
        trace.save(request,"input",None,code,status="invalid",diagnostic=raw or errors)
        trace.export("## Invalid input\n"+failure(request,code,errors))
        print("Input rejected:\n"+errors)
        return code,False
    stuck=[]
    # Work backwards so earlier source coordinates remain stable after insertions.
    for target in reversed(find_sorry_targets(code)):
        _,name,_=target
        key=f"{name}:{target[0]+1}"
        started = time.monotonic()
        prescreen,goal=prescreen_and_goal(code,target,lake,cfg,not args.no_prescreen)
        if prescreen is not None:
            code=splice_sorry(code,target,prescreen)
            log("prescreen","solved",started=started,target=key)
            print(f"{name}: prescreen passed")
            continue
        if not args.no_prescreen:
            log("prescreen","failed",started=started,target=key)
            started = time.monotonic()
        context=fold_context(code,target)
        initial=("Mode: fill\n"+conventions(cfg)+f"Target: {name}\n"
                 "Return only tactic lines replacing the marked placeholder. No sorry.\n"
                 f"Goal:\n{goal}\n\nSource context:\n{context}\n\nHints:\n{hints}")
        prompt=initial
        solved=False
        spent = Counter()
        paired="Last error:\nNo candidate"
        previous=None
        parent=code
        attempted=0
        for iteration in range(1,args.rounds+1):
            ids=trace.reserve(args.n)
            if not ids:
                paired+="\nBudget exhausted"
                break
            attempted=iteration
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(ids)) as executor:
                results=list(executor.map(lambda i: call(prompt, stage="fill", target=key,
                    attempt=iteration, candidate=i+1, event_id=ids[i], retry_of=previous), range(len(ids))))
            rejected=None
            seen=set()
            for request,(result,usage) in zip(ids,results):
                spent.update(usage_fields(usage))
                candidate=tactics_from(result)
                new=splice_sorry(code,target,candidate) if candidate else None
                raw=""
                if not candidate:
                    status=trace.errors.get(request,"empty")
                elif candidate in seen:
                    status="duplicate"
                elif solved:
                    status="unused"
                elif check_forbidden(candidate,cfg.policy.forbidden) or re.search(
                        r"(?m)^\s*(?:import|module|namespace|section|theorem|lemma|def|abbrev|set_option)\b",candidate):
                    status="policy"
                    raw="Candidate violated tactic-only policy"
                    if not rejected and not previous:
                        rejected=(request,new,candidate,raw)
                else:
                    ok,short,raw=local_check(new,lake,cfg)
                    raw=raw or short
                    status="passed" if ok else "failed"
                    if ok:
                        winner=new
                        solved=True
                    else:
                        rejected=(request,new,candidate,short)
                trace.save(request,"fill",key,new,parent,previous,candidate,status,raw)
                if candidate:
                    seen.add(candidate)
            if solved:
                code=winner
                break
            if not seen:
                paired+="\nNo usable response: "+", ".join(trace.errors.get(i,"empty") for i in ids)
                print(f"{name}: FAST-SKIP (all candidates empty)")
                break
            if rejected:
                previous,parent,fragment,short=rejected
                paired=failure(previous,fragment,short)
                prompt=initial+"\n"+paired+"\nLocal symbol hints:\n"+lookup_symbols(short,cfg)
        log("fill","solved" if solved else "stuck",started=started,target=key,rounds=attempted,usage=spent)
        if not solved:
            stuck.append(f"## Target: {name}\n\nGoal:\n{goal}\n\n{paired}\n\n"
                         f"{FENCE}lean\n{context}\n{FENCE}\n")
    remaining=check_forbidden(code,["sorry"])
    if remaining and not stuck:
        stuck.append("## Unhandled placeholders\n\nSome placeholders were not standalone or trailing tactic placeholders.")
    if stuck:
        trace.export("\n".join(stuck))
    ok,errors,_=local_check(code,lake,cfg)
    if not ok:
        print(errors)
    args.checked_partial = ok and bool(stuck)
    return code,ok and not remaining and not stuck

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p, runs=True)
    p.add_argument("--role",default="drafter",choices=["drafter","prover"])
    p.add_argument("--backend",choices=["api","cli","mock"])
    p.add_argument("--model")
    p.add_argument("--effort", "--reasoning-effort", dest="reasoning_effort",
                   help="reasoning effort level (e.g. low, medium, high, xhigh, ultra)")
    p.add_argument("--env",type=Path)
    p.add_argument("--lean-dir",type=Path)
    p.add_argument("--lake")
    p.add_argument("--smoke",action="store_true")
    p.add_argument("--mode",choices=["fill","draft"],default="fill")
    p.add_argument("--file",type=Path)
    p.add_argument("--spec",type=Path)
    p.add_argument("--hints",type=Path)
    p.add_argument("--card")
    p.add_argument("--n",type=int,default=2)
    p.add_argument("--rounds",type=int,default=2)
    p.add_argument("--max-fix-rounds",type=int,default=5)
    p.add_argument("--max-tokens",type=int,default=6144)
    p.add_argument("--no-prescreen",action="store_true")
    p.add_argument("--then-fill",action="store_true")
    p.add_argument("--export-stuck",type=Path)
    p.add_argument("--evidence-dir",type=Path,help="new private directory for source and diagnostics")
    p.add_argument("--max-calls",type=int)
    p.add_argument("--max-sources",type=int)
    p.add_argument("--time-budget",type=float,help="seconds, checked before each model batch")
    p.add_argument("--write",action="store_true")
    p.add_argument("--no-ledger",action="store_true")
    a=p.parse_args()
    if any(v is not None and (v<=0 or not math.isfinite(v)) for v in (a.max_calls,a.max_sources,a.time_budget)):
        p.error("budget limits must be positive and finite")
    if min(a.n,a.rounds,a.max_tokens)<1 or a.max_fix_rounds<0:
        p.error("positive candidate, round and token limits required")
    if a.no_ledger and a.run_id:
        p.error("--no-ledger cannot be combined with --run-id")
    cfg=load_config(a.config,a.root,a.run_id)
    if a.lean_dir:
        set_lean_dir(cfg,a.lean_dir)
    env=load_env_vars(cfg.root_dir,a.env)
    lake=find_lake(cfg,a.lake or env.get("FORMALIZER_LAKE"))
    if not lake:
        p.error("Lake not found")
    role=getattr(cfg.roles,a.role)
    models=role_models(role)
    model=a.model or (models[0] if models else None)
    backend=a.backend or role.backend
    try:
        effort=role_reasoning_effort(role,backend=backend,requested=a.reasoning_effort)
    except ValueError as exc:
        p.error(str(exc))
    try:
        a.trace=Attempts(a,model,cfg.run_id)
    except (ValueError,OSError) as exc:
        p.error(str(exc))
    module=None
    if a.file:
        path=a.file.resolve()
        module=path.relative_to(cfg.lean_dir).as_posix() if path.is_relative_to(cfg.lean_dir) else path.name
    step_id = uuid.uuid4().hex
    def call(prompt, **context):
        call_params={"max_tokens":a.max_tokens}
        if a.reasoning_effort and backend in ("api", "cli"):
            call_params["reasoning_effort"] = a.reasoning_effort
        try:
            return call_role_backend(cfg,a.role,prompt,backend=backend,model=model,env=env,
                                     params=call_params, observation=dict(context, card=a.card,
                                                                         module=module, parent_id=step_id))
        except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as exc:
            if isinstance(exc, ValueError) and cfg.run_id:
                raise
            a.trace.errors[context["event_id"]]="timeout" if isinstance(exc,(subprocess.TimeoutExpired,TimeoutError)) else "error"
            print(f"Backend call failed: {describe_backend_error(exc)}")
            return "",{}
    def log(stage,outcome,*,started=None,target=None,rounds=1,usage=None):
        nonlocal step_id
        elapsed = round(time.monotonic()-started,3) if started is not None else 0
        row_effort = None if stage == "prescreen" else effort
        row = dict(card=a.card,module=module,target=target,stage=stage,role=a.role,
                   backend=backend,model=model,reasoning_effort=row_effort,outcome=outcome,rounds=rounds)
        if cfg.run_id:
            row.update(kind="result",run_id=cfg.run_id,event_id=step_id)
            step_id = uuid.uuid4().hex
        else:
            row.update(elapsed_s=elapsed, **(usage or usage_fields({})))
            if stage in ("draft", "fill") and not row["tokens"]:
                row.update(usage_status="unknown", tokens=None)
        append_ledger_entry(cfg.ledger_path,row,not a.no_ledger)
    hints=read_text(a.hints) if a.hints else ""
    if a.smoke:
        code="import Lean\n\ntheorem add_zero_test (n : Nat) : n + 0 = n := by\n  sorry\n"
        a.no_prescreen=True
        code,ok=fill(a,cfg,lake,call,log,code,hints)
        print("Smoke passed" if ok else "Smoke failed")
        return 0 if ok else 1
    if not a.file:
        p.error("--file required unless --smoke")
    original = None
    if a.mode=="draft":
        spec=read_text(a.spec) if a.spec else ""
        if a.card:
            c=parse_card(resolve_card(cfg,a.card),cfg)
            spec+="\n"+c["assumptions"]+"\n"+c["statement"]+"\n"+c["proof"]
        if not spec.strip():
            p.error("draft requires --spec or --card")
        code,ok=draft(a,cfg,lake,call,log,spec,hints)
        if not ok:
            return 1
        if a.then_fill:
            code,ok=fill(a,cfg,lake,call,log,code,hints)
    else:
        original = read_text(a.file)
        code,ok=fill(a,cfg,lake,call,log,original,hints)
    # Retain verified partial progress even if placeholders remain.
    if a.write:
        if (ok or getattr(a, "checked_partial", False)) and not check_forbidden(
                code,cfg.policy.forbidden,allow_sorry=True):
            a.file.parent.mkdir(parents=True,exist_ok=True)
            if code != original:
                a.file.write_bytes(code.encode())
        else:
            print("Not written: final local check failed.")
            ok=False
    else:
        print(code)
    if a.card and a.write and ok and not check_forbidden(code,["sorry"]):
        log("card","closed")
    return 0 if ok else 1

if __name__=="__main__":
    raise SystemExit(main())
