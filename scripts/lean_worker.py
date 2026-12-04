"""Generate and locally validate Lean skeletons and candidate tactics."""
from __future__ import annotations
import argparse
import concurrent.futures
import re
import subprocess
import textwrap
import time
from pathlib import Path
if __package__:
    from ._common import (add_config_args, load_config, set_lean_dir, find_lake, read_lean_toolchain,
                         read_text, strip_lean_comments, DECL_RE, run_lean, call_role_backend,
                         role_models, load_env_vars, append_ledger_entry, search_mathlib_signatures,
                         extract_source_signatures, resolve_card, parse_card, utf8_stdout)
else:
    from _common import (add_config_args, load_config, set_lean_dir, find_lake, read_lean_toolchain,
                         read_text, strip_lean_comments, DECL_RE, run_lean, call_role_backend,
                         role_models, load_env_vars, append_ledger_entry, search_mathlib_signatures,
                         extract_source_signatures, resolve_card, parse_card, utf8_stdout)

FENCE = chr(96)*3

def check_forbidden(code, forbidden_list, allow_sorry=False):
    """Return matching forbidden tokens; an empty list indicates no lexical match.

    This is a policy lint, not a sandbox or a full Lean parser.
    """
    cleaned=strip_lean_comments(code)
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

def code_block(text):
    match=re.search(re.escape(FENCE)+r"(?:lean|lean4)?[ \t]*\n(.*?)\n?"+re.escape(FENCE),text,re.S|re.I)
    return (match[1] if match else text).strip()

def tactics_from(text):
    code=textwrap.dedent(code_block(text)).strip()
    if code.startswith("by\n"):
        code=textwrap.dedent(code[3:]).strip()
    elif code.startswith("by "):
        code=code[3:].strip()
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
    try:
        result=run_lean(lake,cfg.lean_dir,code)
        raw=(result.stdout+"\n"+result.stderr).strip()
        short="\n".join(line for line in raw.splitlines() if not re.search(r"uses\s+['\x60]sorry",line))[:6000]
        return result.returncode==0,short,raw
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

def tokens(usage):
    return int(usage.get("total_tokens",0) or 0)

def draft(args,cfg,lake,call,log,spec,hints):
    prompt=("Mode: draft\n"+conventions(cfg)+
            "Generate a complete minimal Lean file; unfinished proofs may use sorry. "
            "Do not introduce axioms or change the specification.\n\nSpecification:\n"+spec+
            "\n\nLocal hints:\n"+hints)
    used=0
    code=""
    for attempt in range(1,args.max_fix_rounds+2):
        response,usage=call(prompt)
        used+=tokens(usage)
        code=code_block(response)
        forbidden=check_forbidden(code,cfg.policy.forbidden,allow_sorry=True)
        if not code:
            errors="Empty response"
        elif forbidden:
            errors="Forbidden tokens: "+", ".join(forbidden)
        elif len(code.splitlines())>cfg.lean.max_module_lines:
            errors=f"Module exceeds {cfg.lean.max_module_lines} lines"
        else:
            ok,errors,_=local_check(code,lake,cfg)
            if ok:
                log("draft","passed",rounds=attempt,count=used)
                return code,True
        print(f"Draft attempt {attempt}: rejected")
        prompt=("Mode: draft\n"+conventions(cfg)+"Repair the entire file, preserving statements.\n"
                "Specification:\n"+spec+"\nPrevious code:\n"+code+"\nErrors:\n"+errors+
                "\nLocal symbol hints:\n"+lookup_symbols(errors,cfg)+"\n"+hints)
    log("draft","failed",rounds=args.max_fix_rounds+1,count=used)
    return code,False

def fill(args,cfg,lake,call,log,code,hints):
    if check_forbidden(code,cfg.policy.forbidden,allow_sorry=True):
        print("Input file contains forbidden tokens.")
        return code,False
    baseline,errors,_=local_check(code,lake,cfg)
    if not baseline:
        print("Input file does not compile:\n"+errors)
        return code,False
    stuck=[]
    # Work backwards so earlier source coordinates remain stable after insertions.
    for target in reversed(find_sorry_targets(code)):
        _,name,_=target
        key=f"{name}:{target[0]+1}"
        prescreen,goal=prescreen_and_goal(code,target,lake,cfg,not args.no_prescreen)
        if prescreen is not None:
            code=splice_sorry(code,target,prescreen)
            log("prescreen","solved",target=key,rounds=1,count=0)
            print(f"{name}: prescreen passed")
            continue
        if not args.no_prescreen:
            log("prescreen","failed",target=key,rounds=1,count=0)
        context=fold_context(code,target)
        initial=("Mode: fill\n"+conventions(cfg)+f"Target: {name}\n"
                 "Return only tactic lines replacing the marked placeholder. No sorry.\n"
                 f"Goal:\n{goal}\n\nSource context:\n{context}\n\nHints:\n{hints}")
        prompt=initial
        solved=False
        spent=0
        last_error=""
        attempted=0
        for iteration in range(1,args.rounds+1):
            attempted=iteration
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.n) as executor:
                results=list(executor.map(lambda _: call(prompt),range(args.n)))
            candidates=[]
            for result,usage in results:
                spent+=tokens(usage)
                candidate=tactics_from(result)
                if candidate:
                    candidates.append(candidate)
            if not candidates:
                print(f"{name}: FAST-SKIP (all candidates empty)")
                last_error="All candidates empty"
                break
            for candidate in dict.fromkeys(candidates):
                forbidden=check_forbidden(candidate,cfg.policy.forbidden)
                if forbidden or re.search(r"(?m)^\s*(?:import|module|namespace|section|theorem|lemma|def|abbrev|set_option)\b",candidate):
                    last_error="Candidate violated tactic-only policy"
                    continue
                new=splice_sorry(code,target,candidate)
                ok,last_error,_=local_check(new,lake,cfg)
                if ok:
                    code=new
                    solved=True
                    break
            if solved:
                break
            prompt=initial+"\nPrevious error:\n"+last_error+"\nLocal symbol hints:\n"+lookup_symbols(last_error,cfg)
        log("fill","solved" if solved else "stuck",target=key,rounds=attempted,count=spent)
        if not solved:
            stuck.append(f"## Target: {name}\n\nGoal:\n{goal}\n\nLast error:\n{last_error}\n\n"
                         f"{FENCE}lean\n{context}\n{FENCE}\n")
    remaining=check_forbidden(code,["sorry"])
    if remaining and not stuck:
        stuck.append("## Unhandled placeholders\n\nSome placeholders were not standalone or trailing tactic placeholders.")
    if stuck and args.export_stuck:
        out=args.export_stuck
        if out.is_dir() or not out.suffix:
            out.mkdir(parents=True,exist_ok=True)
            out=out/"stuck.md"
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text("# Proof escalation handoff\n\n"+"\n".join(stuck)+"\n",encoding="utf-8")
    ok,errors,_=local_check(code,lake,cfg)
    if not ok:
        print(errors)
    return code,ok and not remaining and not stuck

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p)
    p.add_argument("--role",default="drafter",choices=["drafter","prover"])
    p.add_argument("--backend",choices=["api","cli","mock"])
    p.add_argument("--model")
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
    p.add_argument("--write",action="store_true")
    p.add_argument("--no-ledger",action="store_true")
    a=p.parse_args()
    if min(a.n,a.rounds,a.max_tokens)<1 or a.max_fix_rounds<0:
        p.error("positive candidate, round and token limits required")
    cfg=load_config(a.config,a.root)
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
    started=time.monotonic()
    module=None
    if a.file:
        path=a.file.resolve()
        module=path.relative_to(cfg.lean_dir).as_posix() if path.is_relative_to(cfg.lean_dir) else path.name
    def call(prompt):
        try:
            return call_role_backend(cfg,a.role,prompt,backend=backend,model=model,env=env,
                                     params={"max_tokens":a.max_tokens})
        except (OSError,RuntimeError,ValueError) as exc:
            print(f"Backend call failed: {type(exc).__name__}")
            return "",{}
    def log(stage,outcome,*,target=None,rounds=1,count=0):
        append_ledger_entry(cfg.ledger_path,
            dict(card=a.card,module=module,target=target,stage=stage,role=a.role,
                 backend=backend,model=model,outcome=outcome,rounds=rounds,tokens=count,
                 elapsed_s=round(time.monotonic()-started,3)),not a.no_ledger)
    hints=read_text(a.hints) if a.hints else ""
    if a.smoke:
        code="import Lean\n\ntheorem add_zero_test (n : Nat) : n + 0 = n := by\n  sorry\n"
        a.no_prescreen=True
        code,ok=fill(a,cfg,lake,call,log,code,hints)
        print("Smoke passed" if ok else "Smoke failed")
        return 0 if ok else 1
    if not a.file:
        p.error("--file required unless --smoke")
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
        code,ok=fill(a,cfg,lake,call,log,read_text(a.file),hints)
    # Retain verified partial progress even if placeholders remain.
    if a.write:
        valid,_,_=local_check(code,lake,cfg)
        if valid and not check_forbidden(code,cfg.policy.forbidden,allow_sorry=True):
            a.file.parent.mkdir(parents=True,exist_ok=True)
            a.file.write_text(code.rstrip()+"\n",encoding="utf-8")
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
