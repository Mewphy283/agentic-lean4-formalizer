"""Build Lean and verify cited declaration origins and axioms."""
import argparse
import re
import subprocess
from collections import defaultdict
if __package__:
    from ._common import add_config_args, load_config, card_files, parse_card, find_lake, run_lean, utf8_stdout, COVERAGE, read_text, lake_environment
else:
    from _common import add_config_args, load_config, card_files, parse_card, find_lake, run_lean, utf8_stdout, COVERAGE, read_text, lake_environment

SORRY_WARNING=re.compile(r"uses\s+['\x60‘]sorry['\x60’]",re.I)

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p)
    p.add_argument("--lake")
    p.add_argument("--list",action="store_true")
    p.add_argument("--card")
    p.add_argument("--strict",action="store_true")
    p.add_argument("--hooks",action="store_true")
    a=p.parse_args()
    cfg=load_config(a.config,a.root)
    if not cfg.math_dir.is_dir():
        p.error("math directory does not exist")
    paths=card_files(cfg.math_dir)
    cards={f.stem:parse_card(f,cfg) for f in paths}
    if len(cards)!=len(paths):
        p.error("duplicate math card ID")
    files={f.stem:f for f in paths}
    decls=defaultdict(set)
    errors=[]
    for card,c in cards.items():
        if re.search(r"^##[ \t]+Lean[ \t]*$",read_text(files[card]),re.M) and c["coverage"] not in COVERAGE:
            errors.append(f"{card}: missing or invalid coverage")
        if c["coverage"] in COVERAGE and not c["decls"]:
            errors.append(f"{card}: missing declaration links")
        for name,rel in c["decls"]:
            if not (cfg.lean_dir/rel).is_file():
                errors.append(f"{card}: missing {rel}")
            decls[rel].add(name)
    if a.card and a.card not in cards:
        p.error("unknown card")
    if a.list:
        for card,c in cards.items():
            print(f"{card}: {c['coverage']} ({len(c['decls'])} links)")
    if errors:
        print("\n".join(errors))
        return 1
    lake=find_lake(cfg,a.lake)
    if not lake:
        p.error("Lake not found")
    build=subprocess.run([str(lake),"build"],cwd=cfg.lean_dir, env=lake_environment(lake), capture_output=True,
                         encoding="utf-8",errors="replace",shell=False)
    output=build.stdout+build.stderr
    print(output,end="")
    if build.returncode or (a.strict and SORRY_WARNING.search(output)):
        return 1
    # The probe is generated locally, not supplied by a backend.
    tick=chr(96)
    if not re.fullmatch(r"[\w'.]+", cfg.lean_lib):
        p.error("invalid library module name")
    lines=["import Lean", f"import {cfg.lean_lib}"]
    for rel,names in sorted(decls.items()):
        mod=rel.removesuffix(".lean").replace("/",".")
        if not re.fullmatch(r"[\w'.]+",mod):
            p.error("invalid module name")
        for name in sorted(names):
            lines.append(f'run_cmd unless (← Lean.findModuleOf? {tick}{name}) == some {tick}{mod} do throwError "Declaration {name} missing from {mod}"')
            lines.append(f"#print axioms {name}")
    if a.card:
        lines.extend(f"#check {name}" for name,_ in cards[a.card]["decls"])
    run=run_lean(lake,cfg.lean_dir,"\n".join(lines)+"\n")
    output=run.stdout+run.stderr
    print(output,end="")
    if run.returncode:
        return 1
    for names in decls.values():
        for name in names:
            match=re.search(rf"'{re.escape(name)}' (?:does not depend on any axioms|depends on axioms:\s*\[([^\]]*)\])",output)
            if not match:
                print(f"{name}: missing axiom report")
                return 1
            axioms={v.strip() for v in (match[1] or "").split(",") if v.strip()}
            if "sorryAx" in axioms or axioms-set(cfg.lean.allowed_axioms):
                print(f"{name}: disallowed axioms")
                return 1
    if a.hooks:
        for command in cfg.hooks.post_verify:
            if not isinstance(command,list) or not command or not all(isinstance(arg,str) for arg in command):
                p.error("hooks must be arrays of argv strings")
            if subprocess.run(command,cwd=cfg.root_dir,shell=False).returncode:
                return 1
    print(f"Verified {sum(map(len,decls.values()))} linked declarations.")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
