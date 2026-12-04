"""Measure blueprint coverage and aggregate metadata-only workflow metrics."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from statistics import mean
from pathlib import Path
if __package__:
    from ._common import add_config_args, load_config, card_files, parse_card, load_ledger, read_text, utf8_stdout
else:
    from _common import add_config_args, load_config, card_files, parse_card, load_ledger, read_text, utf8_stdout

def closure(seed, cards):
    seen, pending = set(), list(seed)
    while pending:
        name = pending.pop()
        if name in seen or name not in cards:
            continue
        seen.add(name)
        pending.extend(cards[name]["links"])
    return seen

def report(cfg, deferred_file=None, show_core=False):
    math = {p.stem: parse_card(p, cfg) for p in card_files(cfg.math_dir)}
    deferred = set(cfg.policy.deferred)
    if deferred_file:
        deferred.update(line.strip().removeprefix("- ").strip() for line in read_text(deferred_file).splitlines()
                        if line.strip() and not line.lstrip().startswith("#"))
    deferred.update(k for k, v in math.items() if v["formalize"] == "deferred")
    counts = Counter(v["coverage"] for v in math.values())
    partial = {k for k,v in math.items() if v["coverage"] == "partial"}
    core = partial - deferred
    result = {"total_math_cards": len(math), "coverage": {k: counts[k] for k in ("full","partial","input","setting","open")},
              "lean_modules": len(list(cfg.lean_lib_dir.rglob("*.lean"))),
              "unique_linked_declarations": len({(src, n) for c in math.values() for n, src in c["decls"]}),
              "partial_core": len(core), "partial_deferred": len(partial & deferred), "targets": {}}
    if show_core:
        groups = defaultdict(list)
        for k in sorted(core):
            groups[math[k]["kind"]].append(k)
        result["core_by_kind"] = dict(groups)
    for directory in cfg.target_dirs:
        rows = []
        for path in card_files(directory):
            card = parse_card(path, cfg)
            direct_math = [k for k in card["links"] if k in math]
            dep = closure(direct_math, math)
            remaining = {k for k in dep if math[k]["coverage"] in {"partial","open"}}
            core_remaining = remaining - deferred
            rows.append({"target": path.stem, "math_closure": len(dep),
                         "complete": not remaining, "near": bool(remaining) and len(core_remaining) <= 3,
                         "remaining_core": len(core_remaining), "remaining_total": len(remaining)})
        result["targets"][str(directory.relative_to(cfg.root_dir)) if directory.is_relative_to(cfg.root_dir) else directory.name] = {
            "total":len(rows),"complete":sum(r["complete"] for r in rows),"near":sum(r["near"] for r in rows),"details":rows}
    return result

def ledger_metrics(rows):
    roles = ("prescreen","drafter","prover","auditor","human")
    target_closures, card_closures = {}, {}
    cards = defaultdict(set)
    tokens, verdicts = Counter(), Counter()
    draft, audit_rounds, canaries = [], [], []
    degraded = 0
    for row in rows:
        role, stage, outcome = (str(row.get(k,"")) for k in ("role","stage","outcome"))
        actor = "prescreen" if stage == "prescreen" else role
        card, target = row.get("card"), row.get("target")
        rounds = row.get("rounds", 0) or 0
        if role in roles:
            tokens[role] += int(row.get("tokens",0) or 0)
        if card and role == "prover":
            cards[card].add((row.get("ts"), row.get("model")))
        elif card:
            cards[card]
        if outcome.lower() in {"pass","passed","closed","solved","success","complete","full"} and actor in roles:
            if target:
                target_closures.setdefault((card,row.get("module"),target), actor)
            elif card and (stage == "card" or outcome.lower() in {"closed","complete","full"}):
                card_closures.setdefault(card, actor)
        if role == "drafter" and stage == "draft":
            draft.append(outcome.lower() in {"pass","passed","success","complete","closed"} and rounds == 1)
        if role == "auditor":
            if outcome in {"PASS","MINOR","CRITICAL","needs-human"}:
                verdicts[outcome] += 1
                degraded += row.get("independence") == "degraded"
            if stage == "audit-fix":
                audit_rounds.append(rounds)
            if stage == "canary" and outcome in {"detected","missed"}:
                canaries.append(outcome == "detected")
    def shares(counter, keys):
        total = sum(counter.values())
        return {k: {"count":counter[k], "percent":round(100*counter[k]/total,2) if total else 0} for k in keys}
    return {"sorry_closure_attribution":shares(Counter(target_closures.values()),roles),
            "card_closure_attribution":shares(Counter(card_closures.values()),roles),
            "average_escalations_per_card":mean(map(len,cards.values())) if cards else 0,
            "drafter_round_1_pass_rate":mean(draft) if draft else None,
            "token_share":shares(tokens,roles),
            "audit":{"verdicts":{k:verdicts[k] for k in ("PASS","MINOR","CRITICAL","needs-human")},
                     "average_fix_rounds":mean(audit_rounds) if audit_rounds else None,
                     "canary_recall_rate":mean(canaries) if canaries else None,"degraded":degraded}}

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p)
    p.add_argument("--deferred-file",type=Path)
    p.add_argument("--show-core",action="store_true")
    p.add_argument("--ledger",action="store_true")
    p.add_argument("--ledger-path",type=Path)
    p.add_argument("--since",type=date.fromisoformat)
    p.add_argument("--json",action="store_true")
    a=p.parse_args()
    cfg=load_config(a.config,a.root)
    result=ledger_metrics(load_ledger(a.ledger_path or cfg.ledger_path,a.since)) if a.ledger else report(cfg,a.deferred_file,a.show_core)
    if a.json:
        print(json.dumps(result,indent=2,ensure_ascii=False))
    else:
        for key,value in result.items():
            print(f"{key}: {json.dumps(value,ensure_ascii=False)}")

if __name__=="__main__":
    main()
