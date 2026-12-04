# Agentic Lean 4 Formalizer

[English](README.md)

Lean 内核能拦住所有证明里的漏洞，**但它拦不住「写歪了的命题」**。让大模型把数学定理翻译成 Lean 4，很容易拿到一个零 `sorry`、编译全绿的结果——仔细一看，却偷偷把 `∃ C, ∀ n` 换成了 `∀ n, ∃ C`，把 `<` 放宽成了 `≤`，把待证结论塞进了 `structure` 字段，甚至造出了一个条件自相矛盾的空真结构。

**Agentic Lean 4 Formalizer** 是一套不绑定具体模型、仅依赖 Python 标准库的 Lean 4 形式化工作流与工具链，用来把 Markdown 数学蓝图卡片逐步落地为 Lean 代码，并把这类「编译通过但数学不对」的静默翻译漂移揪出来。

---

## 它解决什么问题？

社区里已经有不少优秀的 Lean 4 证明搜索 Skill。这个项目重点补齐「项目规模一上来之后」最容易失控的三件事：

1. **蓝图卡片 + 诚实的覆盖度分层。** 每张数学卡都明确标出当前是 `full`（完整覆盖）、`partial`（部分覆盖）、`input`（登记在册的文献输入，而非隐藏公理）还是 `setting`（定义与基础设定）。结合目标/结论卡片的依赖闭包，能一眼看出还差哪几张前置卡就能闭环，也支持把低优先级算例先挂起暂缓。
2. **只看签名的独立忠实度审核。** 每做完 3–5 张卡，`audit_bundle.py` 会把所有策略证明体全部剥掉，只把原卡陈述、Lean 的 `structure`/`def` 定义、定理签名以及内核展开后的 `#check @...` 类型打包交给**严格只读的独立 Auditor**。同时支持混入一张刻意埋坑的 **canary** 卡片，用来检验 Auditor 有没有在敷衍走过场。
3. **零 LLM 消耗的本地脚本链（Python ≥ 3.11，零 `pip` 依赖）。** 卡片简报、一行签名提示提取、0-token 本地策略预筛（`rfl` / `simp` / `simp_all` / `omega`）、`trace_state` 抓 Goal、严格模式 `verify.py`（编译 + 声明归属 + 传递公理白名单）以及可选的升级台账 `ledger.jsonl`，全部用原生 Python 在本地跑完。

---

## 角色怎么分工？

<p align="center">
  <img src="docs/assets/architecture.zh-CN.svg" alt="Agentic Lean 4 Formalizer 角色分工架构图" width="680"/>
</p>

- **Orchestrator（主代理）**：加载 [SKILL.zh-CN.md](SKILL.zh-CN.md) 的任意编程/科研 Agent，只管排优先级、写 ≤50 行的紧凑规格和验收，不亲自下场手写几百行 Lean 或死磕编译报错。
- **Drafter（起草）与 Prover（攻坚）**：都可以接任意兼容 OpenAI 的 API 或本地 CLI；如果不考虑 API 预算，这两个角色完全可以合并成同一个模型。
- **Auditor（独立只读，绝不写代码）**：只负责对照原卡挑错并给出简短的 **Fix Spec**，具体改代码交回 Prover 落地。只要修复方案会改动卡片的 `Assumptions` 或 `Statement`，`run_role.py` 会强制标为 `needs-human`，停下来等作者确认。
- **强制独立检查**：如果 Auditor 与 Drafter 或 Prover 配置了同一个模型名，`run_role.py` 默认直接拒绝执行。如果你手头只有一个模型，可以加 `--allow-same-auditor` 放行，脚本会在报告和台账里强制打上 `independence: degraded` 标记，避免事后混为一谈。

---

## 5 分钟快速上手（装好 `elan` 之后）

环境要求：**Python ≥ 3.11**，以及已在 `PATH` 上的 **[elan](https://github.com/leanprover/elan)**（或通过环境变量 `FORMALIZER_LAKE` 指定 `lake`）。仓库自带的三套示例都是**纯 Lean 4（`v4.36.0`）、零外部依赖**，不需要下载几个 GB 的 Mathlib 缓存。*（首次拉取 Lean 4.36.0 工具链本身会多花一两分钟。）*

### 1. 跑通自带示例的严格验收

在仓库根目录执行：

```sh
python scripts/verify.py --root examples/mini-blueprint --strict
python scripts/check_cards.py --root examples/mini-blueprint
python scripts/coverage_audit.py --root examples/mini-blueprint --show-core
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound
```

想看纯 Lean 4 的范畴论示例，可以跑 [`examples/yoneda-blueprint/`](examples/yoneda-blueprint/)：它完整证明了 Yoneda 引理（包括两个自然性等式）和 Yoneda 嵌入的全忠实性，不依赖 Mathlib。

```sh
python scripts/verify.py --root examples/yoneda-blueprint --strict
python scripts/check_cards.py --root examples/yoneda-blueprint
python scripts/coverage_audit.py --root examples/yoneda-blueprint --show-core
```

再对刻意埋坑的 `examples/audit-demo` 跑一遍完全相同的严格检查：

```sh
python scripts/verify.py --root examples/audit-demo --strict
python scripts/check_cards.py --root examples/audit-demo
python scripts/coverage_audit.py --root examples/audit-demo
```

你会看到 `audit-demo` 里的 6 张卡全部零 `sorry`、只用标准公理、编译全绿——但每一张都有致命的数学忠实度问题（空真结构、偷渡结论、量词倒置、不等式放宽、文献输入范围过宽、漏掉自然性条件）。完整拆解见[纯签名审核案例](docs/audit-case-study.zh-CN.md)。

### 2. 无 API Key 体验「填坑 → 升级 → 混入 canary 审核」全闭环

另开一个终端，启动自带的本地 mock 服务：

```sh
python scripts/mock_llm_server.py --port 8765
```

回到原终端，把三个角色指向这个本地地址：

```sh
# Bash / Zsh
export DRAFTER_BASE_URL=http://127.0.0.1:8765/v1
export PROVER_BASE_URL=http://127.0.0.1:8765/v1
export AUDITOR_BASE_URL=http://127.0.0.1:8765/v1
```

```powershell
# PowerShell
$env:DRAFTER_BASE_URL = "http://127.0.0.1:8765/v1"
$env:PROVER_BASE_URL  = "http://127.0.0.1:8765/v1"
$env:AUDITOR_BASE_URL = "http://127.0.0.1:8765/v1"
```

先做一次冒烟测试，再拿一份 `Practice.lean` 的临时副本跑 `lean_worker.py`（里面故意留了两个 `sorry`：第一个会被 0-token `omega` 直接秒掉，第二个留着触发 `stuck.md` 升级）：

```sh
python scripts/lean_worker.py --root examples/mini-blueprint --backend mock --smoke
python -c "import shutil; shutil.copyfile('examples/mini-blueprint/lean/Blueprint/Practice.lean', 'Practice.lean')"
python scripts/lean_worker.py --root examples/mini-blueprint --backend mock --mode fill --file Practice.lean --write --n 1 --rounds 2 --export-stuck stuck.md
```

最后一条命令预期返回退出码 `1` 并导出 `stuck.md`。接着把它交给 Prover，再试一次混入 canary 的纯签名审核：

```sh
python scripts/run_role.py --root examples/mini-blueprint --role prover --input stuck.md --out prover.md

python scripts/audit_bundle.py --root examples/mini-blueprint triangular-numbers closed-form-input triangular-bound --out audit_bundle.md --canary examples/audit-demo
python scripts/run_role.py --root examples/mini-blueprint --role auditor --input audit_bundle.md --out audit_report.md --canary-meta audit_bundle.canary.json

python scripts/audit_bundle.py --root examples/audit-demo vacuous-structure smuggled-assumption quantifier-swap strictness-drift input-scope-drift missing-naturality --out demo_bundle.md
python scripts/run_role.py --root examples/audit-demo --role auditor --input demo_bundle.md --out demo_report.md
```

打开 `audit_report.md` 可以看到隐藏的 canary 被精准揪出，`demo_report.md` 则会列出 6 处缺陷并把涉及改原命题的项标为 `needs-human`。体验完后按 `Ctrl+C` 停掉 mock 服务，删掉刚才生成的临时文件（`Practice.lean`、`stuck.md`、`prover.md`、`*_bundle.*`、`*_report.md`）即可。

---

## 配置与安全提醒

把 [formalizer.example.toml](formalizer.example.toml) 复制到你自己的蓝图根目录并改名为 `formalizer.toml`，密钥通过环境变量注入（参考 [.env.example](.env.example)）。每个角色都可以各自选择 `api`、`cli`（提示词走 stdin）或 `mock`。包括 Lean 新模块语法开关 `module_system` 和可选宿主钩子 `--hooks` 在内的全部选项，见 [docs/configuration.md](docs/configuration.md)（英文）。

> [!WARNING]
> **请把不可信的生成代码放进真正的沙箱里编译。** Lean 允许在编译期执行代码（如 `#eval`、`run_cmd`、`initialize`、`IO.Process`）。脚本里的 `policy.forbidden` 只是一层顺手的词法拦截，**不能替代安全沙箱**。自动跑大模型生成的 Lean 代码时，务必放在容器或虚拟机中执行。

---

## 用 `ledger.jsonl` 拿真实数据说话

`lean_worker.py` 和 `run_role.py` 每次运行都会往 `.formalizer/ledger.jsonl` 追加一行元数据（角色、模型、通过/卡住/审核结论、轮数、token 总量与耗时；不存提示词、证明正文和密钥，也可加 `--no-ledger` 关闭）。随时可以汇总统计：

```sh
python scripts/coverage_audit.py --root examples/mini-blueprint --ledger --json
```

跑上二三十张卡之后，你就能直接看到便宜的 Drafter 第一轮能吃下多少、升级到 Prover 的频率有多高、Auditor 的 canary 召回率是否稳定，不用靠拍脑袋调参。

---

## 我们的配置

这套工作流是从我们自己的私有数学研究蓝图里提炼出来的，日常使用四角色分工：

| 角色 | 模型 |
| :--- | :--- |
| Orchestrator（主代理） | Gemini Neon |
| Drafter（起草与常规证明） | MiniMax M4 |
| Prover（攻坚与修复） | GPT-6.2 Sol |
| Read-Only Auditor（独立终审） | GPT-6.2 Astra |

我们的 Prover 和 Auditor 同属一个模型家族，严格来说只能算部分独立，所以靠「剥离证明体 + 全新只读会话 + 固定清单 + canary 抽检」来兜底；如果手头有跨厂商的强推理模型做 Auditor，独立性会更好。

截至 2026 年 12 月，这套流程已在一个私有研究蓝图上实战跑通，覆盖 **106 张数学卡片、434 个 Lean 模块、1,958 个链接声明**，经过多轮纯签名审修循环后全量达到 **0 个 `CRITICAL`**。

---

## 文档与协议

- **代理操作手册**：[SKILL.zh-CN.md](SKILL.zh-CN.md) · [English](SKILL.md)
- **进阶阅读**：[纯签名审核案例](docs/audit-case-study.zh-CN.md)（[English](docs/audit-case-study.md)）· [配置参考](docs/configuration.md)
- **协议与格式规范**：[卡片格式](references/card-format.md) · [角色交接协议](references/role-protocol.md) · [Mathlib 检索指南](references/mathlib-search.md)
- **开源协议**：[MIT](LICENSE)
