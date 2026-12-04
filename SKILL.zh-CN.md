---
name: agentic-lean4-formalizer
description: 通过范围明确的起草、证明升级、机械验证和独立只读签名审计，将 Markdown 蓝图卡片形式化为 Lean 4。
---

# 代理操作手册

[English](SKILL.md)

适用于任意编程或科研编排代理（Orchestrator）。参阅[卡片格式](references/card-format.md)、[角色协议](references/role-protocol.md)及[配置说明](docs/configuration.md)。以下命令均从仓库根目录运行，使用随附示例的实际路径；处理自己的蓝图时应统一替换路径。

## 不可违反的边界（方案 A）

- 编排者负责数学意图、依赖顺序和验收。起草者与证明者可以合并，但审计者必须独立、使用新会话、严格只读，模型标识不同且无源码写权限。
- 审计者仅接收签名证据包，不接收证明体、补丁历史或 canary 答案。其职责为诊断和返回修复规格（Fix Spec），绝不写 Lean 代码。只读权限需由外部实施，优先选择跨家族/供应商审计。
- 任何改变卡片 Assumptions 或 Statement 的修复规格（含削弱或加强）必须标记 `changes_statement: true` / `needs-human`。暂停该变更直到作者明确批准，不得让其他代理绕过。
- 不得发明假设，或把文献输入当作已证明结论。深层证明若无法解决，只保留已验证的子集为 `partial` 或升级至人类作者；禁止让审计者证明或修补。构建通过不等于忠实性审计通过。
- Lean 可执行编译期代码。不可信生成代码和依赖必须在真实沙箱、容器或虚拟机内运行；禁用词检查不等于隔离。

## 工作流程

### 1. 定范围和优先级

```sh
python scripts/coverage_audit.py --root examples/mini-blueprint --show-core
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound --hints-out hints.lean
```

沿目标依赖闭包，优先处理上游核心 `partial`/open 卡片，再处理下游主张。尊重暂缓标记，记录条件性输入。阅读简报、直接链接的声明及登记的文献。扩大本地搜索参阅 [Mathlib 检索](references/mathlib-search.md)。

### 2. 编写规格并起草

编写精简的 `spec.md`（不超过 50 行）：声明签名、假设、定义含义、依赖/导入提示、预期覆盖和明确排除范围，不得暗中修改数学。以下可执行练习使用一行规格：

```lean
theorem add_zero_test (n : Nat) : n + 0 = n
```

将该行保存为 `spec.md`，执行：

```sh
python scripts/lean_worker.py --root examples/mini-blueprint --role drafter --mode draft --spec spec.md --file Draft.lean --write
python scripts/lean_worker.py --root examples/mini-blueprint --role drafter --mode fill --file Draft.lean --write --export-stuck stuck.md
```

实际工作用 `--card` 指定卡片 ID，并按需用 `--hints hints.lean` 复用提示。起草验证骨架（暂时允许 `sorry`）；填充先尝试零 token 本地策略，再进行有限轮候选尝试。`--write` 即使返回 1 也可能保留经检查的部分进展；检查文件，不能把含占位符的代码导入已验收的库。起草或初步 elaboration 失败时，不保证产生交接文件。

### 3. 升级未解决目标

练习夹具故意测试失败路径；先运行第 4 步中的小型蓝图严格验证以构建依赖。复制文件而不是修改夹具：

```sh
python -c "import shutil; shutil.copyfile('examples/mini-blueprint/lean/Blueprint/Practice.lean', 'Practice.lean')"
python scripts/lean_worker.py --root examples/mini-blueprint --role drafter --mode fill --file Practice.lean --write --n 1 --rounds 2 --export-stuck stuck.md
```

采用默认 mock 配置时，第二条命令返回 1 并写入交接。仅当本轮确实生成交接文件时执行升级：

```sh
python scripts/run_role.py --root examples/mini-blueprint --role prover --input stuck.md --out prover.md
```

也可按[角色协议](references/role-protocol.md)调用编排者自身的子代理工具。运行器收集升级列表中的提案，不选择或应用经 Lean 验证的补丁。审阅候选方案，在不改变陈述的前提下本地应用，验证并记录剩余缺口。

### 4. 机械验证

实际工作中，从库根模块导入已接受的模块，诚实更新卡片声明链接及覆盖度，然后执行两项检查：

```sh
python scripts/verify.py --root examples/mini-blueprint --strict
python scripts/check_cards.py --root examples/mini-blueprint
```

验证器构建库、检查声明来源及传递公理白名单；严格模式拒绝构建中的 `sorry` 警告。仅在可信宿主配置中可选启用钩子：

```sh
python scripts/verify.py --root examples/mini-blueprint --strict --hooks
```

### 5. 每 3–5 张卡片审计一次

机械检查后进行新一轮仅签名审计。下面示例包含三张卡片及一张独立的故意缺陷 canary：

```sh
python scripts/audit_bundle.py --root examples/mini-blueprint triangular-numbers closed-form-input triangular-bound --out audit_bundle.md --canary examples/audit-demo
python scripts/run_role.py --root examples/mini-blueprint --role auditor --input audit_bundle.md --out audit_report.md --canary-meta audit_bundle.canary.json
```

元数据文件留在编排者一侧，绝不作为审计证据。审计者必须检查非空洞性、定义、强度与量词、输入诚实性和依赖连线。被截断的定义至少评为 `MINOR`，必要时补充签名/定义证据。mock 报告仅检验流程；实际工作通过运行器或受限的新独立子代理按相同判定及 canary 协议进行真正的审计。

即使返回 0 也要阅读报告。漏检 canary（返回 1）使该轮不能被信赖。分离注入缺陷和真实卡片问题，不修补 canary。遇到 `needs-human` 暂停相应数学变更，等待作者批准。不改变陈述的修复规格交给证明者，而非审计者。重复第 4 步，根据修订的源码重新生成证据包，使用新的独立会话复审（尽可能轮换 canary）。重复直至无未解决的阻塞性问题，或记录尚未解决的 `partial`/人工工作。不得仅据有限审计宣称覆盖完整。

### 6. 报告

```sh
python scripts/coverage_audit.py --root examples/mini-blueprint --ledger --json
```

报告实际覆盖度、依赖缺口、显式输入、机械验证、审计判定、canary 结果及是否降级独立性。元数据可选（worker 和运行器使用 `--no-ledger`）；不得推断未记录事件。参阅[审计案例](docs/audit-case-study.zh-CN.md)。
