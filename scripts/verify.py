"""Build Lean and verify cited declaration origins and axioms."""
import argparse
import json
from pathlib import Path
import re
import subprocess
from collections import defaultdict
if __package__:
    from . import _contract
    from ._common import add_config_args, load_config, card_files, parse_card, find_lake, run_lean, utf8_stdout, COVERAGE, read_text, lake_environment
else:
    import _contract
    from _common import add_config_args, load_config, card_files, parse_card, find_lake, run_lean, utf8_stdout, COVERAGE, read_text, lake_environment

SORRY_WARNING=re.compile(r"uses\s+['\x60‘]sorry['\x60’]",re.I)

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p, runs=True)
    p.add_argument("--lake")
    p.add_argument("--timeout", type=int, help="Lean probe timeout in seconds (0 disables)")
    p.add_argument("--list",action="store_true")
    p.add_argument("--card", help="verify only this card and build its linked modules with their imports")
    p.add_argument("--strict",action="store_true")
    p.add_argument("--contract", type=Path, help="trusted, pre-approved JSON specification (implies strict)")
    p.add_argument("--contract-sha256", help="check the original contract fingerprint")
    p.add_argument("--contract-report", type=Path, help="new private report file")
    p.add_argument("--hooks",action="store_true")
    a=p.parse_args()
    if (a.contract_report or a.contract_sha256) and not a.contract:
        p.error("contract options require --contract")
    if a.contract_report and a.contract_report.exists():
        p.error("choose a new --contract-report path")
    cfg=load_config(a.config,a.root,a.run_id)
    if not cfg.math_dir.is_dir():
        p.error("math directory does not exist")
    if a.card is not None and a.hooks:
        p.error("project hooks require whole-library verification (omit --card)")
    try:
        paths=card_files(cfg.math_dir,a.card)
    except ValueError as exc:
        p.error(str(exc))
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
    if a.card and not decls:
        p.error("the selected card has no linked declarations")
    modules = {rel:rel.removesuffix(".lean").replace("/",".") for rel in decls}
    if not all(re.fullmatch(r"[\w']+(?:\.[\w']+)*", m) for m in [cfg.lean_lib,*modules.values()]):
        p.error("invalid module name")
    if a.contract:
        a.strict = True
        try:
            contract = _contract.load_contract(a.contract, a.contract_sha256, decls)
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        print("Contract SHA-256:", contract[1])
    if a.list:
        for card,c in cards.items():
            print(f"{card}: {c['coverage']} ({len(c['decls'])} links)")
    if errors:
        print("\n".join(errors))
        return 1
    lake=find_lake(cfg,a.lake)
    if not lake:
        p.error("Lake not found")
    command=[str(lake),"build"]
    imports = [cfg.lean_lib]
    if a.card:
        imports = sorted(set(modules.values()))
        command.extend("+" + m for m in imports)
        print(f"Card only: {a.card} ({len(imports)} linked modules). No library-wide check.")
    options=dict(cwd=cfg.lean_dir, env=lake_environment(lake), capture_output=True,
                 encoding="utf-8",errors="replace",shell=False)
    if getattr(cfg, "run_id", None):
        if __package__:
            from ._lean_metrics import measured_lean
        else:
            from _lean_metrics import measured_lean
        build=measured_lean(cfg,"build",command,**options)
    else:
        build=subprocess.run(command,**options)
    output=build.stdout+build.stderr
    print(output,end="")
    if build.returncode or (a.strict and SORRY_WARNING.search(output)):
        return 1
    # The probe is generated locally, not supplied by a backend.
    tick=chr(96)
    lines=["import Lean", *("import " + mod for mod in imports)]
    for rel,names in sorted(decls.items()):
        mod=modules[rel]
        for name in sorted(names):
            lines.append(f'run_cmd unless (← Lean.findModuleOf? {tick}{name}) == some {tick}{mod} do throwError "Declaration {name} missing from {mod}"')
            lines.append(f"#print axioms {name}")
    if a.card:
        lines.extend(f"#check {name}" for name,_ in cards[a.card]["decls"])
    if a.contract:
        lines.append(_contract.import_probe(cfg.lean_lib))
        lines.extend(_contract.metadata(t) for t in contract[0]["targets"])
    probe_timeout = a.timeout if a.timeout is not None else getattr(cfg.lean, "verify_timeout", 600)
    if probe_timeout <= 0:
        probe_timeout = None
    try:
        run = run_lean(lake, cfg.lean_dir, "\n".join(lines)+"\n", timeout=probe_timeout,
                       cfg=cfg, stage="probe")
    except subprocess.TimeoutExpired:
        print(f"Lean verification probe timed out after {probe_timeout}s. "
              "Adjust --timeout or lean.verify_timeout (0 disables the timeout).")
        return 1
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
    if a.contract:
        try:
            report = _contract.check(cfg, lake, contract, output, probe_timeout, cards, a.card)
        except (ValueError, OSError) as exc:
            p.error(str(exc))
        if a.contract_report:
            with a.contract_report.open("x", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
        if not report["passed"]:
            return 1
        print("Contract checked. Mathematical scope still requires independent review.")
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
