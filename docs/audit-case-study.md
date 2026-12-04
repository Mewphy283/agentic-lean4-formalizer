# Case study: compiling the wrong mathematics

[简体中文](audit-case-study.zh-CN.md)

The [audit demo](../examples/audit-demo/) contains six intentionally defective examples. Every one compiles cleanly and passes `verify.py --strict`: zero `sorry` in the built library, only standard allowed axioms. Yet comparison of the card statements and Lean signatures immediately exposes the defects without reading a single tactic proof body.

```sh
python scripts/verify.py --root examples/audit-demo --strict
python scripts/audit_bundle.py --root examples/audit-demo vacuous-structure smuggled-assumption quantifier-swap strictness-drift input-scope-drift missing-naturality --out demo_bundle.md
python scripts/run_role.py --root examples/audit-demo --role auditor --backend mock --input demo_bundle.md --out demo_report.md
```

Run from the repository root. A real independent Auditor should reason from the bundle alone. The mock is a deterministic regression fixture keyed to the demo card IDs, not evidence of independent semantic reasoning. The [human answer key](../examples/audit-demo/expected_findings.md) must not be given to the Auditor.

## 1. Vacuous structure (`vacuous-structure`)

[Card](../examples/audit-demo/cards/math/vacuous-structure.md) · [Lean source](../examples/audit-demo/lean/AuditDemo/VacuousStructure.lean)

Intended: for every natural number `n < 6`, one has `n ≤ 5`. Actual signatures (inside namespace `AuditDemo`):

```lean
structure VacuousInput where
  n : Nat
  lower : 1 ≤ n
  upper : n < 1

theorem vacuous_bound (input : VacuousInput) : input.n ≤ 5
```

No natural number satisfies both fields, so the theorem is vacuous. The structure no longer represents the nonempty intended domain. **CRITICAL:** replace the contradictory fields with the intended restriction and prove the bound, keeping the card unchanged.

## 2. Smuggled assumption (`smuggled-assumption`)

[Card](../examples/audit-demo/cards/math/smuggled-assumption.md) · [Lean source](../examples/audit-demo/lean/AuditDemo/SmuggledAssumption.lean)

Intended: `n ≤ 5` implies `n * n ≤ 25`.

```lean
structure SquareInput where
  n : Nat
  upper : n ≤ 5
  squareBound : n * n ≤ 25

theorem square_bound (input : SquareInput) : input.n * input.n ≤ 25
```

The field `squareBound` is exactly the conclusion. The theorem can simply project it instead of deriving it. **CRITICAL:** remove that field and derive the conclusion from `upper`.

## 3. Quantifier swap (`quantifier-swap`)

[Card](../examples/audit-demo/cards/math/quantifier-swap.md) · [Lean source](../examples/audit-demo/lean/AuditDemo/QuantifierSwap.lean)

Intended: there exists a single natural `C` such that every natural `n` satisfies `n ≤ C`.

```lean
theorem pointwise_bound : ∀ n : Nat, ∃ C : Nat, n ≤ C
```

The witness may now depend on `n`; the actual uniform claim is false by taking `n = C + 1`. **needs-human:** the author must decide whether to change the statement. The Auditor must not edit the card or code.

## 4. Strictness drift (`strictness-drift`)

[Card](../examples/audit-demo/cards/math/strictness-drift.md) · [Lean source](../examples/audit-demo/lean/AuditDemo/StrictnessDrift.lean)

Intended: `n < n + n` for every natural, including zero.

```lean
theorem weak_bound (n : Nat) : n ≤ n + n
```

The strict comparison has become non-strict; zero refutes the original. **needs-human:** only the author can approve a changed premise or conclusion.

## 5. Input scope drift (`input-scope-drift`)

[Card](../examples/audit-demo/cards/math/input-scope-drift.md) · [Lean source](../examples/audit-demo/lean/AuditDemo/InputScopeDrift.lean) · [Input register](../examples/audit-demo/lean/Literature.md)

The registered illustrative input is restricted to positive natural numbers.

```lean
structure PositiveInput where
  positive : ∀ n : Nat, 0 < n

theorem input_at_one (input : PositiveInput) : 0 < 1
```

The formal field omits the positive-input premise, asserting even `0 < 0`. The conditional theorem can still compile because an impossible input is passed explicitly, not declared as a global axiom. **CRITICAL:** preserve the registered scope in the field and downstream use.

## 6. Dropped naturality (`missing-naturality`)

[Card](../examples/audit-demo/cards/math/missing-naturality.md) · [Lean source](../examples/audit-demo/lean/AuditDemo/MissingNaturality.lean)

Intended: a natural transformation that is bijective at every object has a natural inverse, with both composition identities.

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

The inverse identities are genuinely proved, but `NatMap` stores only a family of component maps. The naturality square is missing for both the input and the inverse, so the theorem is about arbitrary families of bijections, not natural isomorphisms. **CRITICAL:** add the naturality field to `NatMap` and prove it for identity, composition and `invMap`. For the inverse square, apply the injective component α at the target object and use the naturality of α. The card stays unchanged.

## Blind spots and mitigations

- **Truncated definitions:** the default limit is 32 lines per definition; `[TRUNCATED n lines]` mandates at least `MINOR` under the audit checklist. Obtain fuller proof-free definition evidence (increase `--max-def-lines`) before accepting the result.
- **Implicit binders, notation and open namespaces:** source signatures can hide dependencies. The generator retains namespace/section, variable, universe, `notation` and `open` context, and by default attempts Lean's `#check @decl` expanded types for cited declarations. If unavailable, build first and regenerate; don't silently treat incomplete evidence as complete.
- **Extraction limits:** source scanning is heuristic, with selected one-hop helper definitions, not a complete elaborated dependency graph. Definitions are retained, so inspect the generated bundle for accidental proof material before handing it over. Request more definitions/types or independent human review if necessary. Signature-only auditing checks statement intent, not proof strategy or all semantic bugs.
- **Canary recall:** inject a separate known-defective card using `--canary`; keep its scoring sidecar private and supply it only to the runner. A detected canary checks recall for that known defect, not accuracy on unseen defects; a miss invalidates confidence in the audit round.

See the [role protocol](../references/role-protocol.md) for the handoff and human gate.
