"""Measure blueprint coverage and aggregate metadata-only workflow metrics."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from statistics import mean
from pathlib import Path
if __package__:
    from ._common import add_config_args, load_config, card_files, parse_card, load_ledger, read_text, utf8_stdout, TOKEN_FIELDS
else:
    from _common import add_config_args, load_config, card_files, parse_card, load_ledger, read_text, utf8_stdout, TOKEN_FIELDS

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

def attributed_cards(row):
    batch = row.get("cards", [])
    if not isinstance(batch, list):
        batch = [batch]
    return list(dict.fromkeys(card for card in [row.get("card"), *batch]
                              if isinstance(card, str) and card.strip()))

def card_summary():
    return dict(prover_invoked=False, prover_runs=0, roles={}, drafter_prescreen_solved=0,
                drafter_fill_solved=0, drafter_fill_stuck=0, auditor_verdicts=Counter(),
                canary_outcomes=Counter(), total_tokens=0, total_elapsed_s=0.0, batch_audits=0)

def add_card_event(summary, row, role, stage, outcome, index, batch_size):
    if row.get("kind") != "result":
        add_card_cost(summary, row, role, stage, index, batch_size)
    if row.get("kind") == "call":
        return
    if role == "drafter" and (stage, outcome) in {
        ("prescreen", "solved"), ("fill", "solved"), ("fill", "stuck")
    }:
        summary[f"drafter_{stage}_{outcome}"] += 1
    if role == "auditor":
        if outcome in VERDICTS:
            summary["auditor_verdicts"][outcome] += 1
            if batch_size > 1:
                summary["batch_audits"] += 1
        if stage == "canary" and outcome in {"detected", "missed"}:
            summary["canary_outcomes"][outcome] += 1

def add_card_cost(summary, row, role, stage, index, batch_size):
    stats = summary["roles"].get(role)
    if stats is None:
        stats = dict.fromkeys(("runs", "rounds", "tokens", *TOKEN_FIELDS), 0)
        stats.update(elapsed_s=0.0, models=set(), efforts=set())
        summary["roles"][role] = stats
    stats["runs"] += 1
    stats["rounds"] += row.get("rounds", 0) or 0
    if row.get("model"):
        stats["models"].add(row["model"])
    if row.get("reasoning_effort"):
        stats["efforts"].add(row["reasoning_effort"])
    for field in USAGE_FIELDS:
        quotient, remainder = divmod(visible_count(row, field) or 0, batch_size)
        share = quotient + (index < remainder)
        stats[field] += share
        if field == "tokens":
            summary["total_tokens"] += share
    if stage != "card":
        elapsed = (row.get("elapsed_s", 0) or 0) / batch_size
        stats["elapsed_s"] += elapsed
        summary["total_elapsed_s"] += elapsed
    if role == "prover":
        summary["prover_invoked"] = True
        summary["prover_runs"] += 1

VERDICTS = ("PASS", "MINOR", "CRITICAL", "needs-human")
USAGE_FIELDS = ("tokens", *TOKEN_FIELDS)
REQUEST_FIELDS = ("role", "model", "reasoning_effort")
TIMED = ("call", "lean", "queue", "other")

def is_usage(row):
    if row.get("kind"):
        return row["kind"] in ("call", "host")
    return row.get("role") != "human" and row.get("stage") not in ("card", "prescreen", "canary")

def visible_count(row, field):
    """Legacy writers filled absent counts with zero. Only a tagged zero is measured."""
    status = row.get("usage_status")
    if not is_usage(row) or status == "n/a" or (status == "unknown" and field == "tokens"):
        return None
    value = row.get(field)
    if type(value) is int and (value > 0 or value == 0 and status in ("known", "partial")):
        return value
    return None

def usage_summary(rows):
    """Visible lower bounds for disjoint per-attempt observations, never a bill."""
    applicable = [r for r in rows if r.get("usage_status") != "n/a"]
    visible, missing = {}, {}
    for field in USAGE_FIELDS:
        counts = [v for row in applicable if (v := visible_count(row, field)) is not None]
        visible[field] = sum(counts) if counts else None
        missing[field] = len(applicable) - len(counts)
    writes = {}
    for field in ("cache_write_tokens", "ttl_30m_tokens", "ttl_12h_tokens"):
        values = [v for r in applicable if (v := visible_count(r, field)) is not None]
        writes[field] = dict(visible=sum(values) if values else None, missing=len(applicable)-len(values))
    return dict(visible=visible, missing=missing, cache_writes=writes,
                status=Counter(r.get("usage_status") or "unmarked" for r in rows),
                outcomes=Counter(r.get("outcome") or "unknown" for r in rows),
                calls=sum(r.get("kind") == "call" for r in rows),
                host_steps=sum(r.get("kind") == "host" for r in rows),
                retries=sum(bool(r.get("retry_of")) for r in rows),
                shared=sum(len(attributed_cards(r)) > 1 for r in rows),
                server_model_missing=sum((r.get("server_model") or "unknown") == "unknown" for r in applicable),
                server_effort_missing=sum((r.get("server_effort") or "unknown") == "unknown" for r in applicable))

def lean_resources(rows):
    """Resource counters from different process scopes cannot be combined."""
    scopes = defaultdict(list)
    for row in rows:
        if row["kind"] == "lean":
            scopes[row.get("resource_scope") or "unavailable"].append(row)
    result = {}
    for scope, group in scopes.items():
        visible, samples, measured = Counter(), Counter(), set()
        for row in group:
            for field in ("user_time_ns", "kernel_time_ns", "read_bytes", "write_bytes", "read_ops", "write_ops"):
                value = row.get(field)
                if type(value) is int and value >= 0:
                    visible[field] += value
                    samples[field] += 1
                    measured.add(row["event_id"])
        result[scope] = dict(commands=len(group), measured_processes=len(measured),
                             visible=visible, samples=samples)
    return result

def unique_run_events(rows):
    events = {}
    run_id = None
    for row in rows:
        rid, eid = row.get("run_id"), row.get("event_id")
        if not all(isinstance(v, str) and v.strip() for v in (rid, eid, row.get("kind"))):
            raise ValueError("each run event requires run_id, event_id and kind")
        if run_id is not None and run_id != rid:
            raise ValueError("expected a single run_id")
        run_id = rid
        if eid in events and json.dumps(events[eid], sort_keys=True) != json.dumps(row, sort_keys=True):
            raise ValueError(f"conflicting event_id: {eid}")
        events[eid] = row
    return list(events.values())

def timestamp(value):
    if not value:
        return None
    if not isinstance(value, str):
        raise ValueError("expected an ISO timestamp")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("run timestamps must include a time zone")
    return dt.astimezone(timezone.utc)

def interval_stats(spans):
    """Count each second of concurrent work once even with three or more intervals."""
    changes = Counter()
    for start, end in spans:
        changes[start] += 1
        changes[end] -= 1
    previous = None
    active = total = union = overlap = 0
    for t in sorted(changes):
        if active:
            delta = (t - previous).total_seconds()
            total += active * delta
            union += delta
            if active > 1:
                overlap += delta
        previous = t
        active += changes[t]
    return dict(sum_s=round(total, 6), union_s=round(union, 6), overlap_s=round(overlap, 6))

def timing_summary(rows, start, finish):
    left, right = timestamp(start.get("ts")), timestamp(finish.get("ts"))
    if left and right and right < left:
        raise ValueError("finish precedes start")
    wall = (right - left).total_seconds() if left and right else None
    by_kind, missing, timeouts, completed = defaultdict(list), [], [], []
    blocked, annotated = [], False
    missing_timeout = False
    for row in rows:
        kind = row["kind"]
        if kind not in TIMED:
            continue
        a, b = timestamp(row.get("started_at")), timestamp(row.get("ended_at"))
        if a is None or b is None:
            missing.append(row["event_id"])
            missing_timeout |= row.get("outcome") == "timeout"
            continue
        if b < a or (left and a < left) or (right and b > right):
            raise ValueError(f"invalid interval or outside run: {row['event_id']}")
        by_kind[kind].append((a, b))
        if row.get("outcome") == "timeout":
            timeouts.append((a, b))
        if kind == "call" and row.get("outcome") == "completed":
            completed.append((a, b))
        if isinstance(row.get("blocked"), bool):
            annotated = True
            if row["blocked"]:
                blocked.append((a, b))
    stats = interval_stats(span for spans in by_kind.values() for span in spans)
    timeout = None if missing_timeout else interval_stats(timeouts)["union_s"]
    return dict(stats, wall_s=wall, missing=missing,
                by_kind={k: interval_stats(v) for k, v in by_kind.items()},
                unattributed_s=round(wall - stats["union_s"], 6) if wall is not None else None,
                completed_call_s=interval_stats(completed)["sum_s"],
                blocked_union_s=interval_stats(blocked)["union_s"] if annotated else None,
                timeout_union_s=timeout,
                wall_excluding_timeouts_s=round(wall - timeout, 6) if None not in (wall, timeout) else None)

def host_windows(rows):
    """An EOF snapshot can later be confirmed even if no new usage arrived."""
    turns, closed = defaultdict(list), {}
    for row in rows:
        if row.get("user_step") is None:
            continue
        key = (row["session_id"], row["user_step"])
        if row["kind"] == "host":
            turns[key].append(row)
        elif row["kind"] == "host_boundary" and row.get("stage") == "next_user":
            closed[key] = row["evidence"]
    result = []
    for key, receipts in sorted(turns.items()):
        last = max(receipts, key=lambda row: row["step_index"])
        result.append(dict(session_id=key[0], user_step=key[1], steps=len(receipts),
                           last_step=last["step_index"], closed_by_next_user=closed.get(key) == last["event_id"]))
    return result

def run_metrics(rows):
    """Replay one isolated run. Identical repeated events are idempotent."""
    return observations(unique_run_events(rows))

def observations(rows):
    if not rows:
        raise ValueError("empty run ledger")
    groups, evidence, boundaries = defaultdict(list), {}, {}
    human, usage = [], []
    for row in rows:
        kind = row["kind"]
        if is_usage(row):
            usage.append(row)
            groups[tuple(row.get(k) or "unknown" for k in REQUEST_FIELDS)].append(row)
        if kind in ("start", "finish"):
            if kind in boundaries:
                raise ValueError(f"multiple {kind} events")
            boundaries[kind] = row
        if kind == "human":
            human.append(row)
        if kind in ("start", "finish", "human", "review", "revision", "decision", "result"):
            evidence[row["event_id"]] = {k: row[k] for k in (
                "kind", "ts", "role", "stage", "target", "outcome", "evidence", "parent_id",
                "card", "cards", "module", "independence", "session_id", "version", "same_family",
                "same_provider", "review_mode", "permissions_verified", "input_sha256") if k in row}
    start, finish = boundaries.get("start", {}), boundaries.get("finish", {})
    timing = timing_summary(rows, start, finish)
    complete = finish.get("human_complete") is True and timing["wall_s"] is not None
    return dict(run_id=rows[0]["run_id"], usage=usage_summary(usage), host_windows=host_windows(rows),
                by_request=[dict(zip(REQUEST_FIELDS, key), **usage_summary(group))
                            for key, group in sorted(groups.items())],
                timing=timing, lean_resources=lean_resources(rows),
                human=dict(complete=complete, visible=len(human), count=len(human) if complete else None,
                           by_type=Counter(r.get("stage") or "unknown" for r in human)),
                evidence=evidence)

def ledger_metrics(rows, by_card=False):
    rows = list(rows)
    scoped = any(r.get("run_id") or r.get("kind") for r in rows)
    if scoped:
        rows = unique_run_events(rows)
    roles = ("prescreen","drafter","prover","auditor","human","orchestrator")
    breakdown = {role: dict.fromkeys(TOKEN_FIELDS, 0) for role in roles}
    model_effort = defaultdict(lambda: {"runs": 0, "tokens": 0, "reasoning_tokens": 0, "elapsed_s": 0.0})
    summaries = defaultdict(card_summary)
    target_closures, card_closures = {}, {}
    cards = defaultdict(set)
    tokens, verdicts = Counter(), Counter()
    draft, audit_rounds, canaries = [], [], []
    degraded = 0
    regressions = Counter()
    for row in rows:
        kind = row.get("kind")
        if kind and kind not in ("call", "host", "result"):
            continue
        role, stage, outcome = (str(row.get(k,"")) for k in ("role","stage","outcome"))
        actor = "prescreen" if stage == "prescreen" else role
        card_ids, target = attributed_cards(row), row.get("target")
        rounds = row.get("rounds", 0) or 0
        if role in roles and is_usage(row):
            count = visible_count(row, "tokens") or 0
            tokens[role] += count
            for field in TOKEN_FIELDS:
                breakdown[role][field] += visible_count(row, field) or 0
            me_key = f"{role}:{row.get('model') or 'unknown'}@{row.get('reasoning_effort') or 'unspecified'}"
            me = model_effort[me_key]
            me["runs"] += 1
            me["tokens"] += count
            me["reasoning_tokens"] += visible_count(row, "reasoning_tokens") or 0
            me["elapsed_s"] = round(me["elapsed_s"] + float(row.get("elapsed_s", 0) or 0), 3)
        if role == "auditor" and row.get("review_mode") == "regression":
            if outcome in VERDICTS:
                regressions[outcome] += 1
            continue
        for index, card in enumerate(card_ids):
            escalations = cards[card]
            if role == "prover" and is_usage(row):
                escalations.add(row.get("event_id") or (row.get("ts"), row.get("model")))
            if by_card:
                add_card_event(summaries[card], row, role, stage, outcome, index, len(card_ids))
        if kind == "call":
            continue
        if outcome.lower() in {"pass","passed","closed","solved","success","complete","full"} and actor in roles:
            for card in card_ids or [None]:
                if target:
                    target_closures.setdefault((card,row.get("module"),target), actor)
                elif card and (stage == "card" or outcome.lower() in {"closed","complete","full"}):
                    card_closures.setdefault(card, actor)
        if role == "drafter" and stage == "draft":
            draft.append(outcome.lower() in {"pass","passed","success","complete","closed"} and rounds == 1)
        if role == "auditor":
            if outcome in VERDICTS:
                verdicts[outcome] += 1
                degraded += row.get("independence") == "degraded"
            if stage == "audit-fix":
                audit_rounds.append(rounds)
            if stage == "canary" and outcome in {"detected","missed"}:
                canaries.append(outcome == "detected")
    def shares(counter, keys):
        total = sum(counter.values())
        return {k: {"count":counter[k], "percent":round(100*counter[k]/total,2) if total else 0} for k in keys}
    result = {"sorry_closure_attribution":shares(Counter(target_closures.values()),roles),
            "card_closure_attribution":shares(Counter(card_closures.values()),roles),
            "average_escalations_per_card":mean(map(len,cards.values())) if cards else 0,
            "drafter_round_1_pass_rate":mean(draft) if draft else None,
            "token_share":shares(tokens,roles),
            "token_breakdown":breakdown,
            "model_effort_summary":dict(sorted(model_effort.items())),
            "audit":{"verdicts":{k:verdicts[k] for k in VERDICTS},
                     "average_fix_rounds":mean(audit_rounds) if audit_rounds else None,
                     "canary_recall_rate":mean(canaries) if canaries else None,"degraded":degraded}}
    if regressions:
        result["audit"]["regressions"] = dict(regressions)
    if scoped:
        result["observations"] = observations(rows)
    else:
        legacy = usage_summary([row for row in rows if is_usage(row)])
        result["missing"] = dict(run_id=True, usage=legacy["missing"], status=legacy["status"])
    if by_card:
        for summary in summaries.values():
            for stats in summary["roles"].values():
                stats["models"] = sorted(stats["models"])
                stats["efforts"] = sorted(stats["efforts"])
        result["by_card"] = dict(summaries)
    return result

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    add_config_args(p, runs=True)
    p.add_argument("--deferred-file",type=Path)
    p.add_argument("--show-core",action="store_true")
    p.add_argument("--ledger",action="store_true")
    p.add_argument("--by-card",action="store_true", help="include per-card ledger metrics")
    p.add_argument("--ledger-path",type=Path)
    p.add_argument("--since",type=date.fromisoformat)
    p.add_argument("--json",action="store_true")
    p.add_argument("--prices",type=Path, help="versioned prices per million, for a single measured run")
    a=p.parse_args()
    if a.prices and not a.run_id:
        p.error("--prices requires --run-id")
    if a.run_id and (a.ledger_path or a.since or not (a.ledger or a.by_card)):
        p.error("--run-id requires --ledger or --by-card and cannot use --ledger-path or --since")
    cfg=load_config(a.config,a.root,a.run_id)
    if a.ledger or a.by_card:
        try:
            path = a.ledger_path or cfg.ledger_path
            rows = load_ledger(path, strict=bool(a.run_id))
            if a.run_id and (not rows or any(row.get("run_id") != a.run_id for row in rows)):
                raise ValueError("missing run ledger or mismatched run_id")
            if not a.run_id and any(row.get("run_id") for row in rows):
                if a.since:
                    raise ValueError("cannot filter a run ledger with --since")
                rows = load_ledger(path, strict=True)
            if a.since:
                rows = [row for row in rows if str(row.get("ts", ""))[:10] >= str(a.since)]
            result = ledger_metrics(rows, by_card=a.by_card)
            if a.prices:
                if __package__:
                    from ._pricing import costs
                else:
                    from _pricing import costs
                result["costs"] = costs(unique_run_events(rows), json.loads(read_text(a.prices)))
        except (ValueError, OSError) as exc:
            p.error(str(exc))
    else:
        result = report(cfg,a.deferred_file,a.show_core)
    if a.json:
        print(json.dumps(result,indent=2,ensure_ascii=False))
    else:
        for key,value in result.items():
            print(f"{key}: {json.dumps(value,ensure_ascii=False)}")

if __name__=="__main__":
    main()
