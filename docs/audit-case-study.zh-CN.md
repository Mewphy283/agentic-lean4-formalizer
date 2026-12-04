# 案例：编译通过，但数学表达有误

[English](audit-case-study.md)

[审计示例](../examples/audit-demo/) 包含六个故意埋坑的数学例子。它们全部正常编译并通过 `verify.py --strict`：构建的库中没有 `sorry`，只依赖允许的标准公理。然而，仅比较卡片陈述和 Lean 签名就能立即发现问题，无需阅读任何策略证明体。

```sh
python scripts/verify.py --root examples/audit-demo --strict
python scripts/audit_bundle.py --root examples/audit-demo vacuous-structure smuggled-assumption quantifier-swap strictness-drift input-scope-drift missing-naturality --out demo_bundle.md
python scripts/run_role.py --root examples/audit-demo --role auditor --backend mock --input demo_bundle.md --out demo_report.md
```

从仓库根目录运行。真正的独立审计者应仅依据证据包推理；mock 是按示例卡片 ID 返回固定结果的回归测试夹具，并非独立语义推理的证据。[人工答案](../examples/audit-demo/expected_findings.md) 不得提供给审计者。

## 1. 空洞结构（`vacuous-structure`）

[卡片](../examples/audit-demo/cards/math/vacuous-structure.md) · [Lean 源码](../examples/audit-demo/lean/AuditDemo/VacuousStructure.lean)

预期：任意满足 `n < 6` 的自然数都有 `n ≤ 5`。实际签名（位于命名空间 `AuditDemo`）：

```lean
structure VacuousInput where
  n : Nat
  lower : 1 ≤ n
  upper : n < 1

theorem vacuous_bound (input : VacuousInput) : input.n ≤ 5
```

没有自然数能同时满足两个字段，因此定理是空洞的，结构也不再代表原本非空的定义域。**CRITICAL：** 将矛盾字段替换为预期限制并证明上界，不修改卡片。

## 2. 偷渡假设（`smuggled-assumption`）

[卡片](../examples/audit-demo/cards/math/smuggled-assumption.md) · [Lean 源码](../examples/audit-demo/lean/AuditDemo/SmuggledAssumption.lean)

预期：`n ≤ 5` 蕴含 `n * n ≤ 25`。

```lean
structure SquareInput where
  n : Nat
  upper : n ≤ 5
  squareBound : n * n ≤ 25

theorem square_bound (input : SquareInput) : input.n * input.n ≤ 25
```

`squareBound` 字段恰好就是待证结论；定理只需投影该字段，无须推导。**CRITICAL：** 删除这一字段，从 `upper` 推导结论。

## 3. 量词交换（`quantifier-swap`）

[卡片](../examples/audit-demo/cards/math/quantifier-swap.md) · [Lean 源码](../examples/audit-demo/lean/AuditDemo/QuantifierSwap.lean)

预期：存在一个固定自然数 `C`，使所有自然数 `n` 满足 `n ≤ C`。

```lean
theorem pointwise_bound : ∀ n : Nat, ∃ C : Nat, n ≤ C
```

见证现在可以依赖于 `n`；取 `n = C + 1` 即可反驳原本的一致上界。**needs-human：** 作者必须决定是否改变陈述；审计者不得编辑卡片或代码。

## 4. 严格性漂移（`strictness-drift`）

[卡片](../examples/audit-demo/cards/math/strictness-drift.md) · [Lean 源码](../examples/audit-demo/lean/AuditDemo/StrictnessDrift.lean)

预期：所有自然数（含零）均满足 `n < n + n`。

```lean
theorem weak_bound (n : Nat) : n ≤ n + n
```

严格不等式被替换为非严格不等式；零是原陈述的反例。**needs-human：** 只有作者能够批准修改前提或结论。

## 5. 输入范围漂移（`input-scope-drift`）

[卡片](../examples/audit-demo/cards/math/input-scope-drift.md) · [Lean 源码](../examples/audit-demo/lean/AuditDemo/InputScopeDrift.lean) · [输入登记](../examples/audit-demo/lean/Literature.md)

登记的示例输入仅适用于正自然数。

```lean
structure PositiveInput where
  positive : ∀ n : Nat, 0 < n

theorem input_at_one (input : PositiveInput) : 0 < 1
```

形式化字段丢失了正数前提，甚至断言 `0 < 0`。条件性定理仍然能够编译，因为矛盾的输入作为显式参数传入，并未声明为全局公理。**CRITICAL：** 在字段及下游使用中恢复登记的适用范围。

## 6. 漏掉自然性条件（`missing-naturality`）

[卡片](../examples/audit-demo/cards/math/missing-naturality.md) · [Lean 源码](../examples/audit-demo/lean/AuditDemo/MissingNaturality.lean)

预期：如果自然变换的每个分量都是双射，那么它的逐分量逆映射也是自然变换，且左右复合均为恒等变换。

```lean
structure NatMap {C : SimpleCat} (F G : SimpleFunctor C) where
  app : ∀ X, F.obj X → G.obj X

noncomputable def invMap {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) (h : ComponentwiseBijective α) : NatMap G F

theorem invMap_left_inv {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) (h : ComponentwiseBijective α) :
    NatMap.comp α (invMap α h) = NatMap.id F

theorem invMap_right_inv {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) (h : ComponentwiseBijective α) :
    NatMap.comp (invMap α h) α = NatMap.id G
```

两个逆的等式确实都证明了，但 `NatMap` 只记录各个分量的映射。原变换和逆变换都没有自然性方块，定理实际说的是一族任意双射，而非自然同构。**CRITICAL：** 给 `NatMap` 补上自然性字段，并证明恒等变换、复合及 `invMap` 的自然性。对于逆变换的方块，利用 α 在目标对象处的单射性，再应用 α 的自然性即可。不必修改卡片。

## 盲区与缓解措施

- **截断定义：** 每个定义默认最多保留 32 行；按审计清单，出现 `[TRUNCATED n lines]` 必须至少判为 `MINOR`。接受结果前应取得更完整的无证明体定义证据（增大 `--max-def-lines`）。
- **隐式绑定、记号及打开的命名空间：** 源码签名可能隐藏依赖。生成器保留命名空间/section、variable、universe、`notation` 以及 `open` 上下文，默认尝试使用 Lean 的 `#check @decl` 获取链接声明的展开类型。若不可用，先构建再生成；不得把不完整证据当作完整证据。
- **提取局限：** 源码扫描是启发式的，并包含部分一跳辅助定义，而非完整的 elaboration 依赖图。由于定义被保留，交接前须检查是否混入证明材料。必要时补充定义、类型或独立人工复核。仅签名审计检查陈述意图，并不验证证明策略或所有语义错误。
- **Canary 检出：** 使用 `--canary` 注入独立的已知缺陷卡片，评分元数据保留在编排者侧，仅提供给运行器。成功检出仅说明该已知缺陷被识别，不代表能识别所有未知缺陷；漏检会使该轮审计不可信。

交接与人工审批规则参见[角色协议](../references/role-protocol.md)。
