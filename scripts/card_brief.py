"""Print a card brief and compact local declaration hints."""
import argparse
from pathlib import Path
from collections import defaultdict
if __package__:
    from ._common import (add_config_args, load_config, set_lean_dir, resolve_card, parse_card,
                         literature_blocks, extract_source_signatures, search_mathlib_signatures, utf8_stdout)
else:
    from _common import (add_config_args, load_config, set_lean_dir, resolve_card, parse_card,
                         literature_blocks, extract_source_signatures, search_mathlib_signatures, utf8_stdout)

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p)
    p.add_argument("--card")
    p.add_argument("--modules",nargs="*",default=[])
    p.add_argument("--hints-out",type=Path)
    p.add_argument("--max-decls",type=int,default=65)
    p.add_argument("--mathlib-query",nargs="*",default=[])
    p.add_argument("--lean-dir",type=Path)
    a=p.parse_args()
    cfg=load_config(a.config,a.root)
    if a.lean_dir:
        set_lean_dir(cfg,a.lean_dir)
    wanted=defaultdict(set)
    if a.card:
        c=parse_card(resolve_card(cfg,a.card),cfg)
        print(f"# {c['title']}\nKind: {c['kind']}; Coverage: {c['coverage']}")
        for name in ("assumptions","statement","proof","lean"):
            content=c[name] if name!="proof" else "\n".join(c[name].splitlines()[:45])
            print(f"\n## {name.title()}\n{content}")
        print("\n## Direct math dependencies")
        for dep in c["math_deps"]:
            try:
                d=parse_card(resolve_card(cfg,dep),cfg)
                print(f"- {dep}: {', '.join(n for n,_ in d['decls']) or '(unlinked)'}")
                for name,rel in d["decls"]:
                    wanted[cfg.lean_dir/rel].add(name)
            except ValueError:
                print(f"- {dep}: missing")
        for name,rel in c["decls"]:
            wanted[cfg.lean_dir/rel].add(name)
        for block in literature_blocks(c["id"],cfg):
            print("\n"+block)
    for mod in a.modules:
        path=Path(mod) if mod.endswith(".lean") else Path(*mod.split(".")).with_suffix(".lean")
        wanted[cfg.lean_dir/path]=None
    hints=[]
    for path,names in wanted.items():
        sigs=extract_source_signatures(path,names,a.max_decls)
        if sigs:
            hints.extend([f"-- {path.name}",*sigs])
    hints.extend(search_mathlib_signatures(a.mathlib_query,cfg.lean_dir))
    text="\n".join(hints)
    if a.hints_out:
        a.hints_out.write_text(text+"\n",encoding="utf-8")
    elif text:
        print("\n## Signature hints\n"+text)

if __name__=="__main__":
    main()
