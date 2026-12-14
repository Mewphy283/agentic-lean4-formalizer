# Run observations · 运行数据采集

Use this procedure for measurement. The commands use a synthetic run ID and example labels. Substitute the authorized workspace, actual task, event IDs, session and evidence references. All commands run from the Skill directory.

## 1. Start before dispatch · 开始

```sh
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role orchestrator --event start --card a --version v1 --evidence plan-1 --at 2026-01-01T12:00:00Z
```

- Choose a fresh ID for each independent run. Use the same root and ID throughout. The private ledger is `WORK/.formalizer/runs/demo-01/ledger.jsonl`. Omit `--run-id` for the older step ledger. Keep raw materials, logs and scoring data in approved private storage inaccessible to the Auditor. Use opaque labels in metadata.
- In the plan, identify the input snapshot, roles, permitted tools, expected model and effort, timeouts, retry budget, stopping criteria and cache state. Verify the effective route first. Use `--at` with a timezone for a documented earlier boundary. Otherwise the insertion timestamp is used.
- 每次独立运行另取 ID。记录题面版本、角色、权限、预算和停止条件，先核对派发参数。把私有证据放在审计者不可见的范围内。元数据只写索引，不存提示、证明、凭据、思维过程或无关会话。

## 2. Record attempts and checks · 逐次采集

Add `--root WORK --run-id demo-01` to each relevant command. Use `--card a` or `--cards a,b` where supported. A shared operation goes in once. Keep judging sessions and independent review overhead separate.

| Entry | Evidence |
| --- | --- |
| `lean_worker.py`, `run_role.py` | One `call` per dispatch, including failed or parallel candidates. `result` holds the step verdict. API usage comes from the response. Fresh `codex exec` with one explicit matching model uses JSON automatically. Only the final agent message goes to the worker. Plain CLI usage stays unknown. Mock estimates are excluded. |
| `lean_worker.py`, `audit_bundle.py`, `verify.py` | `lean` events for local candidate checks, expanded types, builds and probes. Timestamps, elapsed seconds, exit status and captured stream fingerprints. Windows resource counters cover the directly launched process, which may be Lake alone. They do not measure physical disk traffic or the full process tree. |
| External CLI or MCP | Import **only attempts outside those runners**. Use a distinct event ID per attempt and link retries with `--retry-of`. Auto-reconnect messages within a single CLI stream are warnings. Record a timeout even without a receipt. |

```sh
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role prover --card a --event-id try-1 --model coder --effort high --outcome timeout --started-at 2026-01-01T12:00:00Z --ended-at 2026-01-01T12:00:30Z
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role prover --card a --event-id try-2 --retry-of try-1 --model coder --effort high --from-codex-json PRIVATE/attempt-2.stdout.jsonl --started-at 2026-01-01T12:00:30Z --ended-at 2026-01-01T12:00:48Z
```

For a single MCP delta use `--backend mcp --prompt-tokens 80 --completion-tokens 10 --cached-tokens 20`. For a cumulative counter use `--session-id s --observed-session s --generation 0 --counter-start 100 --counter-end 160` instead. Record only verified boundaries from the same continuous task and generation. A reset needs a new generation. Omit unavailable readings. Avoid attribution to a model or effort when a window crosses an unresolved switch. Keep separate time intervals for known queues or other work with `--event queue` or `--event other`, adding `--blocked yes` only with dependency evidence.

起草、证明、审核、导出签名和验证命令都带相同的运行 ID。外部调用每次一行，重试另给 ID。共享调用只计一次，脚本已记的调用不要再导入。超时保留在分母和墙时中。累计值只取同一线程、同一代次内可核实的差。跨档位无法拆分时保留可见量，归属留空。不要按计划档位分摊。

## 3. Import the host turn · 宿主快照与补记

```sh
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role orchestrator --card a --from-transcript PRIVATE/transcript.jsonl --session-id SESSION --user-step 0
```

1. For Antigravity use the actual `USER_INPUT.step_index`, which may be nonzero. Only `PLANNER_RESPONSE` receipts in that turn count. For another task turn, select its own starting step. With no embedded session ID, verify the file belongs to the supplied ID. Never search other conversations.
2. At EOF, report a **snapshot**. Once the host has saved the final reply, rerun the identical command outside that turn, for example at the beginning of the next authorized turn. It stops before the next `USER_INPUT`. Check `observations.host_windows[].closed_by_next_user` even if zero new receipts arrived. No background job is installed. If the tail cannot be checked, leave coverage open. A repeated import adds only unseen events. A conflicting ID stops the import.
3. For a bounded timestamp window replace `--user-step 0` with `--since 2026-01-01T11:59:59Z --until 2026-01-01T12:00:48Z`. The interval is open on the left unless `--inclusive-since` is given. Use timezone-aware times. Supports Antigravity, Claude Code and Codex session logs. Retain the original prefix for counter baselines and stable line numbers. Preview with `--dry-run`.

agy 只读取获准的当前会话。用任务对应的用户输入步号划界。文件末尾仅表示当前快照，最终回复落盘后在终端或下一轮授权操作开始时原样重跑，遇到下一条用户输入即停止。只补新增步骤，未复查尾部就注明缺口。不要把宿主工具输出中的子调用回执再算给主控。

## 4. Record judgments and finish · 裁决与结算

```sh
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role auditor --event review --event-id r1 --stage signature --target q1 --version v1 --outcome needs-human --evidence audit-1 --at 2026-01-01T12:01:00Z
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role human --event-id h1 --stage clarification --target q1 --outcome approved --evidence author-1 --at 2026-01-01T12:02:00Z
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role orchestrator --event revision --event-id v2 --parent-id r1 --stage amendment --target q1 --version v2 --outcome pending --evidence diff-1 --at 2026-01-01T12:02:20Z
python scripts/run_role.py --root WORK --run-id demo-01 --record-only --role orchestrator --event finish --outcome partial --evidence report-1 --at 2026-01-01T12:02:30Z
python scripts/coverage_audit.py --root WORK --run-id demo-01 --ledger --by-card --json
```

Record real interventions only. Use distinct evidence IDs for self-assessment, signature review, independent coverage and revisions. Simulated decisions use `--event decision --stage simulation`. Preserve the original verdict. Mark `--human-complete` at finish only if all interventions are documented, including a verified absence. Use the original delivery boundary for post-session reconciliation. Match all example times to the actual run.

Read `observations` in the report.

- `usage.visible` and `by_request` give observed lower bounds. Input includes cache reads and output includes reasoning. Add each subset only when the source reports it separately from its parent. Check `missing`, `status`, retries and timeouts. Model and effort labels come from requests or host records. Only explicit response fields are server echoes.
- `timing.wall_s` includes retries and timeouts. Interval unions avoid double counting parallel work. Inspect `missing`, overlaps and unattributed time. Excluding timeout intervals is a secondary diagnostic. A transcript gap cannot establish work time. The compatibility view `by_card.total_elapsed_s` sums attributed steps only. Use `observations` for all missing values and delivery times.
- `human.visible` counts recorded events. `human.count` stays null without both boundaries and a complete log. Paid amounts and human work hours are optional only with direct evidence. No recovery request is required.

自报、只读签名审查、科学复评与新版本分别留证。模拟裁决和自动重试不计人工。结束时保留失败、超时或待判状态。按请求角色、模型与档位报告可见输入加输出，缓存和推理子项不重复加。并行区间取并集，缺失记未知，只有实测零才写零。人工介入记录不全时只报有证据的次数与类型。实付金额、人工实际工时和服务端未回显的档位无需补估。

## 5. Compare costs · 分开算账

```sh
python scripts/coverage_audit.py --root WORK --run-id case1 --ledger --prices prices.json --json
```

Copy [synthetic prices](../examples/mini-blueprint/prices.json) and supply a dated source, service tier, currency and per-million rates. Map the reported server ID first, then the wire ID, then the requested ID if neither was returned. Each request uses the long tier only above its inclusive input threshold. Ordinary input excludes cache reads and writes. Output includes reasoning. Use a flat write rate or report both retention counts. For external inclusive receipts use `--record-only` with `--prompt-tokens`, `--cached-tokens`, `--cache-write-tokens`, `--completion-tokens` and, where applicable, `--ttl-30m-tokens` and `--ttl-12h-tokens`. Supply explicit zero only when observed.

合成价表示范字段。每百万 token 分档，按单次含缓存输入选择。普通输入扣除读写，输出已含推理。供应商若给的是净输入，先按其口径归一化。缺写入、缺费率、跨档宿主累计、截断或未映射模型会留下缺项。填入 `expected_requests` 对照独立派发总数，才能发现整条记录丢失。比较 `subtotal` 和 `api_equivalent`，严禁把部分小计报为总额。模拟调用不计费。

Optional `metered_paid` and `subscription` objects each require `run_id`, `evidence`, `scope`, `currency` and `amount`. They echo separately submitted accounting evidence. The tool never retrieves a bill. Record a shared subscription once per billing period and keep quota observations in the evidence. Never apportion a monthly subscription automatically or add an estimate to payments.

按量实付和固定订阅可分别提供上述凭据字段。只填可查金额，证据用私有索引。共享月费每账期只在总账登记一次，额度和限流另记。不得与估算相加。
