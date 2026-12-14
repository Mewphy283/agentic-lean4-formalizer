# Delivery and repair checks · 交付与修订

Use a disposable, isolated project and an approved Lean toolchain. The scripts execute Lean, Lake and trusted specification expressions. Use a fresh private path for every output. Keep raw sources, reports and diagnostics outside the reviewer's workspace. All commands below run at the skill root. Replace the example project consistently.

在隔离副本中运行。规格会作为 Lean 表达式执行，需预先审定。输出路径每次新建。原稿、原始诊断、验收报告和评分答案均留在主控侧。示例从 Skill 根目录运行。

## 1. Freeze the expected interface · 先定题

Copy [contract.json](../examples/mini-blueprint/contract.json) before drafting. Write the approved scope, version, allowed inputs with their owners and source references. Each target needs an exact linked name, module and expected type, plus a separate use type and term containing `$decl`. Use single-line expressions. Optional `universes`, `open` and `open_scoped` are lists of Lean names. Keep types independent of the candidate. Have the author resolve any missing reference or changed premise.

在起草前独立确认规格。写明范围、版本、允许输入及来源。每个目标填写全名、模块、预期完整类型、下游类型及实际使用 `$decl` 的单行表达式。可选字段见上。预先另存 SHA-256 值。例中仅核对一个条件式结论，不把所需的闭式公式算成已证明结果。

```sh
python -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('examples/mini-blueprint/contract.json').read_bytes()).hexdigest())"
python scripts/check_cards.py --root examples/mini-blueprint
python scripts/verify.py --root examples/mini-blueprint --contract examples/mini-blueprint/contract.json --contract-sha256 PIN --contract-report verified.json
python scripts/audit_bundle.py --root examples/mini-blueprint triangular-numbers closed-form-input triangular-bound --strict --contract examples/mini-blueprint/contract.json --contract-sha256 PIN --contract-report verified.json --out review.md
```

Run the digest command at approval and the other commands once the work is ready. Replace `PIN` with the digest saved at approval. A contract implies strict build, origin and transitive axiom checks. Inspect the full environment probe, immediate type and available body references and fingerprints in the private report. Each downstream check imports only its target module, assigns `@name` to the expected type and runs the use case with auto-implicit variables off. An early verification error can leave no report. Accept only a fresh, successful run. The report covers listed targets only. The artifact cross-check assumes the usual Lake build paths.

批准时计算指纹。交付时运行其余命令，将 `PIN` 换成原始指纹。构建、来源和传递公理检查通过后，从环境查看实际签名、直接依赖与可见的证明依赖。每项另跑只导入目标模块的赋型和调用。提前失败可能没有报告。严格签审可比对已通过的规格、库源码与默认 Lake 路径中的编译件。核对相关定义、条件来源、量词与组装方式。编译器允许定义等价，不能自动判定数学忠实性、依赖的科学合法性或用例是否真正考验了目标。尚缺主结论记 `partial`。变更前提或陈述记 `needs-human`。


For a single-card delivery add `--card triangular-bound` to **both** check and verify, and request **only** `triangular-bound` in the bundle. A local report has a `verified_card` and covers only its links. For integration keep the full commands above. A contract already enables strict checks. Report matching covers the verified card inputs, project sources in the compiled import graph, build configuration, axiom policy and target artifacts. Regenerate older reports. A report cannot authorize a changed statement.

单卡交付时，卡检和验证均加 `--card triangular-bound`，签名包仅列该卡。局部报告的 `verified_card` 标明范围。整库集成沿用上面的完整命令。带规格的验证已含严格检查。签审比对核验时的题面、导入图中的项目源码、构建配置、公理策略和目标编译件。旧版报告需重新生成。修改题面仍需作者批准。

## 2. Independent review · 独立审查

Use `audit_bundle.py --strict` for acceptance. Missing links, failed type extraction and truncated definitions stop export. Review the exact bundle for omitted definitions or leaked hints, including free text and source snippets. Extraction is heuristic. Keep the answer key and private report separate. Give only the reviewed bundle to a fresh read-only session. Record the first verdict before revealing history. Check the scientific scope independently.

```sh
python scripts/run_role.py --root WORK --role auditor --input review.md --out verdict.md --contributor-model solver-id --contributor-model editor-id
```

For a CLI reviewer, use `--audit-workdir EMPTY_DIR` with an empty directory outside the project and a command that works there. The runner changes the working directory and places any temporary prompt file there. It does not prevent a process from opening arbitrary absolute paths. Limit file and tool access externally.

命令行签审可用 `--audit-workdir EMPTY_DIR` 指定工程外空目录，避免直接在含证明和账本的目录启动。启动命令必须能在该目录运行。此选项只改变工作目录和临时提示文件位置，外部仍需限制可读路径和可用工具。

List every solver, alias and substantive editor with `--contributor-model`, including an orchestrator who edits. Replace both example IDs. For a measured run, pass the same `--run-id` and supplement the recorded identities. Without evidence `independence: unknown` allows diagnosis only. Actual isolation and provider identity need separate confirmation. Read the [verdict](role-protocol.md#auditor-verdict) even on exit 0. Preserve the first decision. After repairs repeat the checks and use `--regression` with a fresh session and output path.

逐个用 `--contributor-model` 列出求解者、别名和实质改稿者，包含参与改稿的主控。示例 ID 按实际情况替换。计量时传相同 `--run-id` 并补齐漏记者。证据不足记 `unknown`，与 `degraded` 一样只供诊断。实际隔离和服务方身份另行确认。退出 0 也须阅读判定。保留初判，修后复验，在新会话用 `--regression` 另存复审。

Strict export includes full relevant definitions by default. An explicit `--max-def-lines` still blocks truncated evidence. Check the original card, definitions, projections and assumptions before sharing. Automatic helper selection is heuristic. Supply any missing context before accepting a result.

严格包默认保留相关完整定义。显式设置 `--max-def-lines` 导致截断时仍阻止导出。转交前人工核对原题、定义、结构体投影和前提。辅助定义按启发式提取，签收前补齐缺项。

<a id="repair"></a>

## Optional repair diagnosis · 按需修订归因

```sh
python scripts/lean_worker.py --root WORK --mode fill --file Candidate.lean --evidence-dir PRIVATE/attempts --export-stuck PRIVATE/handoff.md --max-calls 6 --max-sources 4 --time-budget 300
python scripts/check_repair.py --root WORK --header Header.lean --names shortName
python scripts/check_repair.py --root WORK --parent Parent.lean --parent-lines 18:20 --child Child.lean --child-lines 18:21 --reference LocalFix.lean --reference-lines 18:19 --out PRIVATE/replay.json
```

Calls and distinct submitted files share limits across draft and fill within one invocation. The time limit stops new model batches and permits in-flight calls and local checks to finish. Prescreen work uses no model calls. A repeated file has a new request ID and the same source hash. Inspect `duplicate_of` and `parent_request` in the private per-attempt JSON. Keep the evidence directory even if no usable answer arrives. The retry uses the last checked failure in submission order. Verify the selected fragment, goal and diagnostics before escalation. Full files use content hashes of the UTF-8 text submitted to Lean.

请求和不同稿数按本次命令累计。时间上限在派发每批前检查，已发请求和本地检查可继续完成。重试选取按提交顺序最后一个有编译诊断的失败片段。相同稿、无稿和超时分别留记录。私有目录按内容指纹保存实际送检源码，并保存请求、父稿、差异和诊断。初稿失败或输入不通过也可交回断点。不要上传整个目录。

Use the original imports and opens in `Header.lean`. Lean must expose its resolver there. Inspect the returned candidates and types before qualifying a name. Avoid replacing every occurrence. For replay, select matching whole syntactic blocks with inclusive, one-based ranges. The trusted reference changes only the parent's selected block. The script checks the parent, reference, child block in the reference, reference block in the child, and whole child. It caches identical probes. Inspect the raw outcomes. Exit 0 requires a repaired target, no isolated outside failure and a passing whole file. Exit 1 includes unresolved cases. Exit 2 indicates a setup error.

按原 `import/open` 查询可见候选及类型，逐处消歧。使用能访问 Lean 解析器的原头部。复编时按各稿实际行号选同一完整语法块，起止行都计入，首行为 1。对照稿只改父稿选段，且应已知可编译。分别移植目标段及其余部分，报告目标段是否修好、外部是否新增失败、整稿是否通过。超时、对照不成立或两个改动交互时保留未知。连锁诊断不能按报错条数归因。若修订改变接口、块内混有多个错误或边界不可比，人工保留未知。修后重跑第 1 步。
