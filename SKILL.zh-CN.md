---
name: agentic-lean4-formalizer
description: 为 Markdown 蓝图卡片起草与修复 Lean 4 证明，核对单卡，或执行含独立签名审查的正式交付。
---

# Lean 4 蓝图工作

[English](SKILL.md)

日常修改或本地核对只读第 1 节。正式交付在**起草前**先读第 2 节。需要计量或校准时才读第 3 节。命令在 skill 根目录执行，项目与卡片名按实际情况统一替换。

复制工具时保留与 `scripts/` 同级的 `formalizer.example.toml`。Lake 会写入构建文件，只读任务请在副本中运行。

保持前提和结论，明确列出文献输入。遇到改题只暂停相关变更，标为 `needs-human` 并等待作者批准。尚未完成的工作保留 `partial`。Lean 可以在编译期执行代码，不可信代码及依赖须放入沙箱、容器或虚拟机。

## 1. 日常证明

先读目标卡及必要依赖。编辑元数据时查[卡片格式](references/card-format.md)。固定题面可按需取简报，其中含证明摘录。独立发现任务应使用另行批准的题面和看不到旧答案的隔离工作区。

```sh
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound
python scripts/check_cards.py --root examples/mini-blueprint --card triangular-bound
python scripts/verify.py --root examples/mini-blueprint --card triangular-bound --strict
```

已有卡片用后两条命令核对卡片结构、出链、关联模块、声明归属和传递公理。Lake 自动构建导入依赖。只要求本地核对时，到这里报告验证范围、遗留问题和显式输入即可。

在私有副本里起草或修复。派发材料前按[配置说明](docs/configuration.md)核对接收者、权限和实际后端。可直接修改，也可在约定预算内使用 worker。下面的示例填充已有临时文件。

```sh
python scripts/lean_worker.py --root WORK --file Draft.lean --write --export-stuck NEW.md --max-calls 4
```

新建骨架加 `--mode draft --spec spec.md --then-fill`。一次命令内保持依赖不变。退出 1 也可能保留已检查的部分进展。先查看文件，只按[角色协议](references/role-protocol.md)转交本轮断点。需要时才做[符号检索](references/mathlib-search.md)或[修订归因](references/verification.md#repair)。

## 2. 正式验收

按[交付步骤](references/verification.md)在起草前冻结作者确认的规格，含完整类型、输入来源和下游用例。单独保存指纹。交付时检查卡片结构，按指纹运行一次合约验证，已含严格检查。整库集成时省略 `--card`。

向受外部权限限制的全新只读签审会话仅提供已检查过的严格签名包。签审者须独立于全部求解者及实质改稿者，未计量时也要登记贡献者标识。签审者只提出修复规格。阅读判定，解决阻断项，修改后重新验证并独立复审。机械验证、独立审查和数学适用范围分别报告。模拟、独立性降级或未知均不能用于正式签收。

## 3. 实验

实测从开始时执行[采集规程](references/collection.md)。注入缺陷校准按[canary 协议](references/role-protocol.md#canary-protocol)执行。答案、历史和回执留在私有侧。缺失观测单列，有限校准只支持该次测试的结论。
