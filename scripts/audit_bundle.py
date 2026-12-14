"""Prepare a proof-free evidence bundle for an independent statement audit."""
import argparse
import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
if __package__:
    from ._contract import load_contract, digest, snapshot, environment, card_digest
    from ._common import (add_config_args, load_config, set_lean_dir, resolve_card, parse_card, read_text,
                         literature_blocks, source_declarations, strip_lean_comments, find_lake,
                         run_lean, card_files, utf8_stdout)
else:
    from _contract import load_contract, digest, snapshot, environment, card_digest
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

DEFINITIONS = {"structure", "class", "inductive", "def", "abbrev"}


def selected(decls, names, include_all=False, types=""):
    # Structure projections have no stand-alone source declaration. Keep their
    # parent definition. The compiled check must still resolve each exact name.
    owners = {d["full_name"] for d in decls if d["kind"] in {"structure","class"}}
    fields = {n for n in names if n.rpartition(".")[0] in owners}
    wanted = names | {n.rpartition(".")[0] for n in fields}
    direct = [d for d in decls if d["full_name"] in wanted or d["name"] in wanted]
    missing = names - fields - {key for d in direct for key in (d["name"], d["full_name"])}
    refs = types + " " + " ".join(d["text"] if d["kind"] in DEFINITIONS else d["signature"] for d in direct)
    chosen = list(direct)
    remaining = [d for d in decls if d["kind"] in DEFINITIONS and d not in direct]
    while remaining:
        tokens = set(re.findall(r"[\w']+", refs))
        more = [d for d in remaining if include_all or d["name"].split(".")[-1] in tokens]
        if not more:
            break
        chosen.extend(more)
        refs += " " + " ".join(d["text"] for d in more)
        remaining = [d for d in remaining if d not in more]
    return chosen, missing, refs


def source_evidence(path, names, max_lines, linked=True, strict=False, types="", references=None):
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
                if re.match(r"^\s*(?:@\[|(?:include|omit|set_option)\b|theorem|lemma|def|abbrev|structure|class|inductive)",lines[j]):
                    break
                context.append((j, lines[j].rstrip()))
                j+=1
    decls=source_declarations(path)
    chosen, missing, ref = selected(decls, names, linked and not strict, types)
    if references is not None:
        references.update(re.findall(r"[\w']+", ref))
    chunks=[]
    if strict:
        # Compiled types are authoritative. Omit lexical theorem blocks and their local context.
        context = [(i, line) for i, line in context if not any(
            d["start"] <= i < d["end"] for d in decls)]
    for d in chosen:
        if strict and d["kind"] not in DEFINITIONS:
            continue
        if d["kind"] in {"theorem","lemma","instance"}:
            body=d["signature"]
        else:
            parts=d["text"].splitlines()
            body="\n".join(parts[:max_lines])
            if max_lines is not None and len(parts)>max_lines:
                body+=f"\n-- [TRUNCATED {len(parts)-max_lines} lines]"
        chunks.append((d["start"], f"-- {d['full_name']}\n{body}"))
    if missing:
        chunks.append((len(lines), "-- Signatures not found: "+", ".join(sorted(missing))))
    return "\n".join(body for _, body in sorted(context+chunks, key=lambda item: item[0]))

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("cards",nargs="+")
    add_config_args(p, runs=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--lean-dir",type=Path)
    p.add_argument("--lake")
    p.add_argument("--strict",action="store_true",help="require compiled types and untruncated evidence")
    p.add_argument("--contract",type=Path,help="include the approved scope, inputs and expected types")
    p.add_argument("--contract-sha256")
    p.add_argument("--contract-report",type=Path,help="verify the source snapshot against a successful verification")
    p.add_argument("--no-expanded-types",action="store_true")
    p.add_argument("--max-def-lines", type=int, help="preview defaults to 32, strict includes full relevant definitions")
    p.add_argument("--canary",type=Path)
    p.add_argument("--canary-meta",type=Path)
    a=p.parse_args()
    if (a.contract_sha256 or a.contract_report) and not a.contract:
        p.error("contract options require --contract")
    if a.strict and (a.no_expanded_types or a.out.exists()):
        p.error("strict bundle requires expanded types and a new output path")
    if a.max_def_lines is None and not a.strict:
        a.max_def_lines=32
    if a.max_def_lines is not None and a.max_def_lines<1:
        p.error("--max-def-lines must be positive")
    cfg=load_config(a.config,a.root,a.run_id)
    if a.lean_dir:
        set_lean_dir(cfg,a.lean_dir)
    paths=[(resolve_card(cfg,card),cfg) for card in a.cards]
    metadata=None
    if a.canary:
        def canary_meta_for(path, blueprint_root):
            for mp in (path.with_suffix(".json"),path.parent/"canary-meta.json",
                       blueprint_root/"canary-meta.json"):
                if mp.is_file():
                    meta=json.loads(read_text(mp))
                    if meta.get("card",path.stem)==path.stem and (meta.get("expected_defect") or meta.get("expected_any")):
                        out={"card":path.stem}
                        if meta.get("expected_defect"):
                            out["expected_defect"]=meta["expected_defect"]
                        if meta.get("expected_any"):
                            out["expected_any"]=meta["expected_any"]
                        return out
            m=re.search(r"(?m)^expected_defect:\s*(.+)$",read_text(path))
            return {"card":path.stem,"expected_defect":m[1].strip()} if m else None
        if a.canary.is_dir():
            can_cfg=load_config(root_override=a.canary)
            candidates=card_files(can_cfg.math_dir) or card_files(a.canary)
            eligible=[(path,canary_meta_for(path,can_cfg.root_dir)) for path in candidates]
            eligible=[(path,meta) for path,meta in eligible if meta]
            if not eligible:
                p.error("canary directory contains no card with expected_defect metadata")
            path,metadata=eligible[0]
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
            metadata=canary_meta_for(path,can_cfg.root_dir)
        if not metadata:
            p.error("canary requires expected_defect metadata")
        if any(existing.resolve()==path.resolve() for existing,_ in paths):
            p.error("canary already present among requested cards")
        paths.append((path,can_cfg))
    chunks=["# Formal statement audit",CHECKLIST,FENCE+"json",json.dumps(SCHEMA,indent=2),FENCE]
    modules=defaultdict(set)
    config_by_lean={}
    issues=[]
    cards = {}
    for path,local_cfg in paths:
        c=parse_card(path,local_cfg)
        if local_cfg is cfg and a.contract_report:
            cards[c["id"]] = card_digest(cfg, c)
        config_by_lean[local_cfg.lean_dir]=local_cfg
        if not c["assumptions"] or not c["statement"] or not c["decls"]:
            issues.append("missing statement, assumptions or linked declarations for "+c["id"])
        chunks.extend([f"\n## Card: {c['id']}",
                       "### Assumptions",c["assumptions"],"### Statement",c["statement"],
                       "### Literature",*literature_blocks(c["id"],local_cfg),"### Lean",*[name for name,_ in c["decls"]]])
        for name,rel in c["decls"]:
            modules[(local_cfg.lean_dir,rel)].add(name)
    if a.contract:
        try:
            doc, sha=load_contract(a.contract,a.contract_sha256,
                                   {rel:names for (base,rel),names in modules.items() if base==cfg.lean_dir})
            if a.contract_report:
                report=json.loads(read_text(a.contract_report))
                if (not isinstance(report,dict) or report.get("passed") is not True or
                        report.get("contract_sha256")!=sha or
                        report.get("allowed_axioms")!=cfg.lean.allowed_axioms or
                        report.get("environment")!=environment(cfg.lean_dir) or
                        not cards.items() <= report.get("cards", {}).items() or
                        report.get("project_sources")!=snapshot(cfg, report.get("probe", ""))):
                    p.error("verification report does not match this contract, card or source snapshot")
                for t in doc["targets"]:
                    rel=Path(*t["module"].split("."))
                    artifact=cfg.lean_dir/".lake"/"build"/"lib"/"lean"/rel.with_suffix(".olean")
                    records=[r for r in report.get("targets",[]) if r.get("name")==t["name"]]
                    if (len(records)!=1 or records[0].get("passed") is not True or
                            records[0].get("source_sha256")!=digest(cfg.lean_dir/rel.with_suffix(".lean"))
                            or records[0].get("olean_sha256")!=digest(artifact)):
                        p.error("verified target has changed or is absent")
        except (ValueError,OSError) as exc:
            p.error(str(exc))
        chunks.extend(["### Approved scope",doc["scope"],"### Allowed inputs",doc["inputs"],
                       "### Expected types",*[t["name"]+" : "+t["type"] for t in doc["targets"]]])
        print("Contract SHA-256:",sha)
    helpers = defaultdict(set)
    for (lean_dir,rel),names in modules.items():
        path=lean_dir/rel
        module=rel.removesuffix(".lean").replace("/",".")
        if not re.fullmatch(r"[\w']+(?:\.[\w']+)*",module):
            p.error("invalid module name")
        types = ""
        if not a.no_expanded_types:
            local = config_by_lean[lean_dir]
            lake = find_lake(local,a.lake)
            code = [f"import {module}"]
            if a.strict:
                code = ["import Lean", *code, "set_option pp.explicit true",
                        "set_option pp.universes true", "set_option pp.fullNames true"]
            for name in sorted(names):
                if a.strict:
                    code.append(f'run_cmd unless (← Lean.findModuleOf? `{name}) == some `{module} do throwError "wrong module"')
                code.append(f"#check @{name}")
            try:
                proc=run_lean(lake,lean_dir,"\n".join(code)+"\n",cfg=local,stage="expanded_types")
                if proc.returncode == 0:
                    types=proc.stdout.strip()
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass
        references = set()
        chunks.extend([f"\n## Module: {rel}",FENCE+"lean",
                       source_evidence(path,names,a.max_def_lines,strict=a.strict,types=types,references=references),FENCE])
        if types:
            chunks.extend(["### Expanded types",FENCE,types,FENCE])
        elif not a.no_expanded_types:
            chunks.append("### Expanded types unavailable")
        if not path.is_file():
            continue
        # Include referenced definitions even from modules with other linked names.
        for mod in re.findall(r"(?m)^(?:public )?import (?:all )?([\w.]+)",strip_lean_comments(read_text(path))):
            imported=lean_dir/Path(*mod.split(".")).with_suffix(".lean")
            if not imported.is_file():
                continue
            linked = modules.get((lean_dir,imported.relative_to(lean_dir).as_posix()), set())
            for d in source_declarations(imported):
                if (d["kind"] in DEFINITIONS and d["full_name"] not in linked and
                        d["name"].split(".")[-1] in references):
                    helpers[imported].add(d["full_name"])
    for imported, names in helpers.items():
        chunks.extend([f"### Helper definitions: {imported.stem}",FENCE+"lean",
                       source_evidence(imported,names,a.max_def_lines,False,a.strict),FENCE])
    for marker in ("(source missing)", "Signatures not found:", "-- [TRUNCATED", "### Expanded types unavailable"):
        if any(marker in chunk for chunk in chunks):
            issues.append(marker)
    if a.strict and any(re.search(r"(?m)^\s*(?:expected_defect:|expected_any:|Coverage:|## Proof\b|## Expected findings\b)",chunk)
                        for chunk in chunks):
        issues.append("unexpected scoring, proof or coverage material")
    if a.no_expanded_types:
        chunks.append("## Source-only preview\nCompiled types were explicitly omitted. Do not sign off.")
    if issues:
        if a.strict:
            p.error("incomplete audit evidence: "+", ".join(issues))
        chunks.append("## Incomplete audit evidence\n"+"\n".join(issues))
    if metadata:
        meta_path=a.canary_meta or a.out.with_suffix(".canary.json")
        if a.strict and meta_path.exists():
            p.error("choose a fresh metadata path")
        if meta_path.resolve()==a.out.resolve():
            p.error("canary metadata must be separate from the audit bundle")
        meta_path.write_text(json.dumps(metadata,indent=2)+"\n",encoding="utf-8")
    a.out.write_text("\n\n".join(chunks)+"\n",encoding="utf-8")
    print(f"Wrote audit bundle: {a.out}")

if __name__=="__main__":
    main()
