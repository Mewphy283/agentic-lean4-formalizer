"""Prepare a proof-free evidence bundle for an independent statement audit."""
import argparse
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
if __package__:
    from ._common import (add_config_args, load_config, set_lean_dir, resolve_card, parse_card, read_text,
                         literature_blocks, source_declarations, strip_lean_comments, find_lake,
                         run_lean, card_files, utf8_stdout)
else:
    from _common import (add_config_args, load_config, set_lean_dir, resolve_card, parse_card, read_text,
                         literature_blocks, source_declarations, strip_lean_comments, find_lake,
                         run_lean, card_files, utf8_stdout)

CHECKLIST = """## Audit instructions
Read only. Evaluate the supplied evidence; never edit statements or source files.
- Non-vacuity: are hypotheses satisfiable and conclusions nontrivial?
- Strength & Quantifiers: do all quantifiers, directions and assumptions match?
- Definition Faithfulness: do formal definitions encode the stated concepts?
- Literature Input Honesty: distinguish assumed input from proved results.
- Cross-Card Wiring: do dependencies and cited declarations match?
- Truncation Rule: rate any [TRUNCATED ...] definition at least MINOR.
- Statement-Change Rule: if Assumptions or Statement must change, set changes_statement
  to true and use needs-human for that finding and the overall verdict.
Return Markdown analysis followed by exactly one final fenced JSON block with this schema.
Allowed verdicts: PASS, MINOR, CRITICAL, needs-human; findings may be empty on PASS.
"""
FENCE=chr(96)*3
SCHEMA={"verdict":"PASS","findings":[{"card":"card-id","verdict":"MINOR",
                                   "defect":"description of the defect","changes_statement":False}]}

def source_evidence(path, names, max_lines, linked=True):
    if not path.is_file():
        return "(source missing)"
    source=strip_lean_comments(read_text(path))
    lines=source.splitlines()
    context=[]
    for i,line in enumerate(lines):
        if re.match(r"^\s*(?:namespace|(?:public )?section|end)\b",line):
            context.append((i, line.rstrip()))
        elif re.match(r"^\s*(?:variable|universe|open|(?:local |scoped )?notation)\b",line):
            context.append((i, line.rstrip()))
            indent=len(line)-len(line.lstrip())
            j=i+1
            while j<len(lines) and lines[j].strip() and len(lines[j])-len(lines[j].lstrip())>indent:
                if re.match(r"^\s*(?:@\[|theorem|lemma|def|abbrev|structure|class|inductive)",lines[j]):
                    break
                context.append((j, lines[j].rstrip()))
                j+=1
    decls=source_declarations(path)
    direct=[d for d in decls if d["full_name"] in names or d["name"] in names]
    defs={"structure","class","inductive","def","abbrev"}
    # Include definitions in the cited module and referenced one-hop helpers.
    references=" ".join(d["text"] if d["kind"] in defs else d["signature"] for d in direct)
    chosen=[]
    for d in decls:
        if d in direct or (d["kind"] in defs and
                           (linked or re.search(r"(?<![\w'.])"+re.escape(d["name"])+r"(?![\w'])",references))):
            chosen.append(d)
    chunks=[]
    for d in chosen:
        if d["kind"] in {"theorem","lemma","instance"}:
            body=d["signature"]
        else:
            parts=d["text"].splitlines()
            body="\n".join(parts[:max_lines])
            if len(parts)>max_lines:
                body+=f"\n-- [TRUNCATED {len(parts)-max_lines} lines]"
        chunks.append((d["start"], f"-- {d['full_name']}\n{body}"))
    missing=names-{d["full_name"] for d in direct}-{d["name"] for d in direct}
    if missing:
        chunks.append((len(lines), "-- Signatures not found: "+", ".join(sorted(missing))))
    return "\n".join(body for _, body in sorted(context+chunks, key=lambda item: item[0]))

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("cards",nargs="+")
    add_config_args(p)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--lean-dir",type=Path)
    p.add_argument("--lake")
    p.add_argument("--no-expanded-types",action="store_true")
    p.add_argument("--max-def-lines",type=int,default=32)
    p.add_argument("--canary",type=Path)
    p.add_argument("--canary-meta",type=Path)
    a=p.parse_args()
    if a.max_def_lines<1:
        p.error("--max-def-lines must be positive")
    cfg=load_config(a.config,a.root)
    if a.lean_dir:
        set_lean_dir(cfg,a.lean_dir)
    paths=[(resolve_card(cfg,card),cfg) for card in a.cards]
    metadata=None
    if a.canary:
        def expected_defect(path, blueprint_root):
            for mp in (path.with_suffix(".json"),path.parent/"canary-meta.json",
                       blueprint_root/"canary-meta.json"):
                if mp.is_file():
                    meta=json.loads(read_text(mp))
                    if meta.get("card",path.stem)==path.stem and meta.get("expected_defect"):
                        return meta["expected_defect"]
            m=re.search(r"(?m)^expected_defect:\s*(.+)$",read_text(path))
            return m[1].strip() if m else None
        if a.canary.is_dir():
            can_cfg=load_config(root_override=a.canary)
            candidates=card_files(can_cfg.math_dir) or card_files(a.canary)
            eligible=[(path,expected_defect(path,can_cfg.root_dir)) for path in candidates]
            eligible=[(path,defect) for path,defect in eligible if defect]
            if not eligible:
                p.error("canary directory contains no card with expected_defect metadata")
            path,expected=eligible[0]
        else:
            path=a.canary.resolve()
            can_cfg=cfg
            for parent in path.parents:
                if (parent/"formalizer.toml").is_file():
                    can_cfg=load_config(parent/"formalizer.toml")
                    break
                if (parent/"cards").is_dir() and (parent/"lean").is_dir():
                    can_cfg=load_config(root_override=parent)
                    break
            expected=expected_defect(path,can_cfg.root_dir)
        if not expected:
            p.error("canary requires expected_defect metadata")
        if any(existing.resolve()==path.resolve() for existing,_ in paths):
            p.error("canary already present among requested cards")
        paths.append((path,can_cfg))
        metadata={"card":path.stem,"expected_defect":expected}
    chunks=["# Formal statement audit",CHECKLIST,FENCE+"json",json.dumps(SCHEMA,indent=2),FENCE]
    modules=defaultdict(set)
    config_by_lean={}
    for path,local_cfg in paths:
        c=parse_card(path,local_cfg)
        config_by_lean[local_cfg.lean_dir]=local_cfg
        chunks.extend([f"\n## Card: {c['id']} — {c['title']}",
                       "### Assumptions",c["assumptions"],"### Statement",c["statement"],
                       "### Literature",*literature_blocks(c["id"],local_cfg),"### Lean",c["lean"]])
        for name,rel in c["decls"]:
            modules[(local_cfg.lean_dir,rel)].add(name)
    for (lean_dir,rel),names in modules.items():
        path=lean_dir/rel
        chunks.extend([f"\n## Module: {rel}",FENCE+"lean",
                       source_evidence(path,names,a.max_def_lines),FENCE])
        if not a.no_expanded_types:
            lake=find_lake(config_by_lean[lean_dir],a.lake)
            if lake:
                module=rel.removesuffix(".lean").replace("/",".")
                code=f"import {module}\n"+"\n".join(f"#check @{n}" for n in sorted(names))+"\n"
                try:
                    proc=run_lean(lake,lean_dir,code)
                    chunks.extend(["### Expanded types" if not proc.returncode else "### Expanded types unavailable",
                                   FENCE,proc.stdout+proc.stderr,FENCE])
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    chunks.append("### Expanded types unavailable")
    # One-hop references to definitions in explicitly imported project modules.
    for (lean_dir,rel),names in modules.items():
        path=lean_dir/rel
        if not path.is_file():
            continue
        declarations=source_declarations(path)
        ref=" ".join(d["signature"] for d in declarations if d["full_name"] in names or d["name"] in names)
        for mod in re.findall(r"(?m)^(?:public )?import\s+([\w.]+)",strip_lean_comments(read_text(path))):
            imported=lean_dir/Path(*mod.split(".")).with_suffix(".lean")
            if not imported.is_file() or (lean_dir,imported.relative_to(lean_dir).as_posix()) in modules:
                continue
            helpers={d["full_name"] for d in source_declarations(imported)
                     if d["kind"] in {"def","abbrev","structure","class","inductive"} and
                     re.search(r"(?<![\w'])"+re.escape(d["name"])+r"(?![\w'])",ref)}
            if helpers:
                chunks.extend([f"### Helper definitions: {mod}",FENCE+"lean",
                               source_evidence(imported,helpers,a.max_def_lines,False),FENCE])
    if metadata:
        meta_path=a.canary_meta or a.out.with_suffix(".canary.json")
        if meta_path.resolve()==a.out.resolve():
            p.error("canary metadata must be separate from the audit bundle")
        meta_path.write_text(json.dumps(metadata,indent=2)+"\n",encoding="utf-8")
    a.out.write_text("\n\n".join(chunks)+"\n",encoding="utf-8")
    print(f"Wrote audit bundle: {a.out}")

if __name__=="__main__":
    main()
