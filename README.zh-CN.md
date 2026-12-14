# Agentic Lean 4 Formalizer

[English](README.md) · [代理手册](SKILL.zh-CN.md) · [配置说明](docs/configuration.md) · [审核案例](docs/audit-case-study.zh-CN.md)

`lake build` 只能证明代码符合 Lean 形式类型，不能保证形式类型忠实表达了你的数学命题。哪怕全库零 `sorry` 编译通过，翻译过程仍可能悄悄交换量词、放宽严格不等式、构造空真定义域，甚至把待证结论塞进前提结构体。

**Agentic Lean 4 Formalizer** 脱胎于 100+ 张数学卡片、400+ 个 Lean 模块的真实数学物理科研形式化实战：将 Markdown 蓝图卡片与 Lean 4 声明绑定，把低摩擦的单卡日常证明与带规格指纹的正式验收彻底解耦，并用零 Token 本地机械校验配合全新只读会话的独立签名审查（`Auditor`）守住数学忠实度。

<p align="center">
  <img src="docs/assets/architecture.zh-CN.svg" alt="Lean 4 多角色形式化与独立只读签审架构" width="680"/>
</p>

## 实战岗位选型与多模型实测

多代理形式化能否跑通、返工多少，核心取决于**谁当总控、谁写证明、谁做独立盲审**。基于数学物理推导与 Lean 4.36.0 证明套件的同题受控实测，我们直接给出经过验证的岗位路由结论：

- **推荐主力组合：** **`GPT-6.3 Astra (xhigh)`**（或 `GPT-6.2 Astra (xhigh)`）担任 **Orchestrator 主控** · **`GPT-6.2 Sol (xhigh)`** 担任 **Drafter & Prover 起草与证明攻坚** · 全新严格只读会话的 **`GPT-6.3 Astra (xhigh / ultra)`**（或跨家族强推理模型）担任 **Auditor 独立签审**。
- **Orchestrator 主控必须选更强的推理模型，不能省。** 拆解物理与数学前提、划定接口范围、归因编译报错对主控的推理稳定性和交付纪律要求极高。在 15 道数学物理推导与 Lean 故障修复同题评测（单题严控 `240 秒`、`1,600 字符`上限）中，**`GPT-6.2 Astra (xhigh)`** 与 **`GPT-6.2 Sol (xhigh)`** 均取得 **15/15** 零超时严格通过，其中 `Astra (xhigh)` 在最高难度题组上的总耗时比 `Sol` **快 34.7%**（`161.1 秒` vs `246.7 秒`）；而 **`Gemini 4 Neon (High)`** 在同一限额下仅通过 **4/15**（出现 `8` 次超时与 `3` 次超长）。在端到端 `主控 / 证明 / 签审` 组合矩阵实测中，**`Astra / Sol / Astra` (`xhigh`)** 是唯一 **2/2** 全流程一次性跑通并满足跨模型独立签审的配置，每个验收目标的额度消耗不到全 Astra 方案的一半。
- **Prover 岗位上，`GPT-6.2 Sol (xhigh)` 明显强于 `Astra`。** 通用推理强不等于一次写出能过 Lean 4 类型检查的证明。在多步科研目标成对首稿测试中（每题两次独立首稿），**`GPT-6.2 Sol (xhigh)`** 首稿直接编译通过 **2/4**，而 **`GPT-6.2 Astra (xhigh)`** 为 **0/4**（反复在结构体投影预期类型和未限定 `simp` 引理上撞墙）；在 6 个全新证明合成题族（限时 `240 秒`）上，**`GPT-6.2 Sol (xhigh)`** 首轮一次通过 **6/6**，领先 **`GPT-6.3 Astra (xhigh)`**（**5/6**，回执中位耗时更快：`74.5 秒` vs `118.7 秒`）与 **`GPT-6.2 Astra (xhigh)`**（**4/6**）。一旦给出 Lean 编译器原生报错，两者在配对修复中均能达到 **5/5**（且无日志盲修时 `Astra` 更少改坏区外步骤）。因此重型证明构造应交由 **`GPT-6.2 Sol (xhigh)`** 主攻（接口清晰的小引理可按需让 `GPT-6.3 Astra (xhigh)` 快速起草），把 **`Astra (xhigh)`** 留给总控拆题与只读签审，各展所长。
- **最新的 `DeepSeek Flash 1214`（`High` / `Max`）在当前 Lean 证明场景下仍与 `GPT-6.2 Sol (xhigh)` 有明显差距，且开到 `Max` 并无增益。** 我们在 Lean 4.36.0（纯 `Std`，单次限时 `210 秒`）上对 6 道合成补证明题（首稿被拒后最多重试 1 次）与 3 道共用报错修复题（相同坏稿与 Lean 诊断，单次作答）进行了同题对照：

| 实测指标（Lean 4.36.0 + Std） | `GPT-6.2 Sol (xhigh)` | `DeepSeek Flash 1214 (High)` | `DeepSeek Flash 1214 (Max)` |
|---|---:|---:|---:|
| 6 道补证明 · 原流程首稿 | 3/6 | 2/6 | 3/6 |
| 6 道补证明 · 原流程最多重试 1 次 | **6/6** | 3/6 | 5/6 |
| 6 道补证明 · 统一公共缩进后首稿 | **6/6** | 5/6 | 4/6 |
| 6 道补证明 · 统一公共缩进后含重试 | **6/6** | **6/6** | 5/6 |
| 3 道共用修复（原流程 → 统一公共缩进后） | 0/3 → **3/3** | **3/3** → **3/3** | 1/3 → 2/3 |
| 6 道首稿总耗时（单题中位数） | **71.1 s** (10.9 s) | 138.3 s (**7.6 s**) | 94.4 s (8.1 s) |
| 6 道含重试总耗时 | **127.9 s** | 509.4 s | 200.9 s |

`DeepSeek Flash 1214 (High)` 在短题上响应轻快（首稿中位仅 `7.6 秒`），但在复杂归纳题上容易出现长尾卡顿（含重试总耗时达 `509.4 秒`，含 1 次 `210 秒`超时），首稿一次准确率也落后于百发百中的 **`GPT-6.2 Sol (xhigh)`**（`5/6` vs `6/6`）。将 `Flash 1214` 从 `High` 拉高到 `Max` 后，9 次初始调用耗时更长（`196.2 秒` vs `173.4 秒`）、输出 Token 增加 **19%**（`45,740` vs `38,420`），统一缩进后的首稿通过率反而从 **5/6 降至 4/6**、共用修复从 **3/3 降至 2/3**。主力 Prover 仍应首选 **`GPT-6.2 Sol (xhigh)`**；若引入 `DeepSeek Flash 1214` 做低成本前置快筛，保持 **`High`** 档即可，不必升到 `Max`。

> **为什么要区分“原流程”与“统一公共缩进”？** CLI 模型经常把整段 tactic 代码块统一缩进两格；早期 worker 先做首行 `strip()` 再 `dedent`，会把合法证明切出布局错误（直接导致 `Sol` 的 3 道合法修复从 `3/3` 被误判为 `0/3`）。`v0.2.0` 已在 `lean_worker.py` 中内置整段公共缩进归一化；将两者并列展示，更能说明评测时剥离工具导入噪声对准确选模的重要性。

## 快速上手：核对单张卡片

仅依赖 Python 3.11+ 标准库，将 Lake 加入 `PATH` 或设置 `FORMALIZER_LAKE`。随附三套示例工程均锁定 Lean `4.36.0`，无任何外部包依赖。因 Lake 会写出构建产物，建议在仓库临时副本根目录运行：

```sh
python scripts/check_cards.py --root examples/mini-blueprint --card triangular-bound
python scripts/verify.py --root examples/mini-blueprint --card triangular-bound --strict
```

该示例在**调用者显式提供闭式公式输入**的前提下证明三角数上界。传入 `--card` 时，脚本仅核对目标卡片结构与出链、按需构建所关联模块及其导入依赖，并验证关联声明的模块归属与 `#print axioms` 传递公理白名单（`--strict` 同时拒绝任何含 `sorry` 的编译警告），允许库根与无关卡片暂未完工。**整库集成验收时，将两条命令的 `--card triangular-bound` 去掉即可。**

建库时参阅[卡片格式](references/card-format.md)；用 `scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound` 零 LLM 消耗提取单卡简报与签名提示；用 `scripts/coverage_audit.py --root examples/mini-blueprint --show-core` 跨依赖闭包排定攻坚优先级。

## 正式交付与独立签名审查

起草代码前，先按[规格合约样例](examples/mini-blueprint/contract.json)冻结经作者确认的完整目标类型、允许的显式文献输入与最小下游调用表达式（`$decl`），并独立保存 SHA-256 指纹。交付时按[交付与修订指南](references/verification.md)执行合约验证（自动开启严格模式，并在干净导入环境下核验编译产物赋型与实际调用）。

主控代理对范围与验收负责：

1. **严格隔离签审上下文。** 仅将剥离证明体的严格签名包（`audit_bundle.py --strict`）交给受外部权限限制的全新只读 `Auditor` 会话。
2. **强制求解与签审模型分离。** 通过重复传入 `--contributor-model` 申报所有求解模型与实质改稿者（或绑定实测 `--run-id`）。默认拒绝与写码/证明同模型的签审配置；强制降级（`--allow-same-auditor`）或未申报贡献者会被标记为 `degraded` 或 `unknown`（仅供诊断，不可用于正式签收）。
3. **改题必经人类作者拍板。** 即使命令退出码为 `0` 也必须阅读判定报告。`Auditor` 只输出修复规格（Fix Spec）而不直接改码；任何标记 `changes_statement: true` 的发现都会按[角色协议](references/role-protocol.md)自动升级为 `needs-human`。

自建项目时将 [formalizer.example.toml](formalizer.example.toml) 复制为蓝图根目录的 `formalizer.toml`，密钥保存在版本控制之外。**由于 Lean 支持编译期执行任意代码，生成代码与不可信依赖务必在真实容器、沙箱或虚拟机内编译。**

## 零密钥离线演练与计量采集

内置示例自带确定性离线模拟回复。保持三个角色的服务地址与密钥环境变量为空、使用全新输出路径，即可在无 API Key 的环境下完整跑通“局部预筛 → 断点转交 Prover → 注入缺陷（Canary）独立签审”闭环：

```sh
python scripts/verify.py --root examples/mini-blueprint --strict
python -c "import shutil; shutil.copyfile('examples/mini-blueprint/lean/Blueprint/Practice.lean', 'Practice.lean')"
python scripts/lean_worker.py --root examples/mini-blueprint --file Practice.lean --write --n 1 --rounds 2 --export-stuck stuck.md
```

`lean_worker.py` 会先用本地策略解出算术子目标，对剩余目标按预期返回退出码 `1` 并导出断点交接单 `stuck.md`。接着调用 `Prover` 获取候选补丁，并用带埋坑卡片的签名包演练 `Auditor` 校准：

```sh
python scripts/run_role.py --root examples/mini-blueprint --role prover --input stuck.md --out prover.md
python scripts/verify.py --root examples/audit-demo --strict
python scripts/audit_bundle.py --root examples/mini-blueprint triangular-bound --strict --out audit_bundle.md --canary examples/audit-demo
python scripts/run_role.py --root examples/mini-blueprint --role auditor --input audit_bundle.md --out audit_report.md --canary-meta audit_bundle.canary.json --contributor-model mock-drafter
```

欢迎进一步查看 `examples/audit-demo` 与[审核案例详解](docs/audit-case-study.zh-CN.md)：其中收录了 6 张零 `sorry` 通过 `verify.py --strict` 却“证明了错误数学命题”的典型缺陷卡（空洞结构、偷渡结论、量词交换、严格不等式漂移、文献输入范围扩大、遗漏自然性条件）。

开展多模型评测或成本核算时，按[运行数据采集规程](references/collection.md)从首条命令起传入相同的 `--run-id`，即可逐次记录细分 Token（输入、缓存读、缓存写、输出、思考链）、增量导入宿主会话转录（支持 `Antigravity`、`Claude Code`、`Codex`）、合并并行墙时区间，并按外部费率表（`prices.json`）核算 API 等价成本。日常使用默认仅向 `.formalizer/ledger.jsonl` 写入轻量步骤元数据（可随时用 `--no-ledger` 关闭）。

[配置说明](docs/configuration.md) · [交付与修订](references/verification.md) · [角色协议](references/role-protocol.md) · [数据采集](references/collection.md) · [Mathlib 检索](references/mathlib-search.md) · [许可证](LICENSE)
