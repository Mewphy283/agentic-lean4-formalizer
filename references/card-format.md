# Markdown blueprint card format

See the [mini blueprint](../examples/mini-blueprint/) for complete examples. Use unique filename stems throughout the cards directory (case-insensitive); those stems are card IDs. The supported frontmatter subset is scalar fields and simple lists between `---` delimiters.

```markdown
---
kind: theorem
---
# Triangular bound

## Assumptions
Use the [recurrence](triangular-numbers.md) and the explicit [closed-form input](closed-form-input.md).

## Statement
For every natural n, tri(n) ≤ n * n, conditional on the closed-form input.

## Proof
For n = 0 use the recurrence. For n ≥ 1, n ≤ n²; expand the closed form and use linear arithmetic.

## Lean
Coverage: full.

- [Blueprint.triangular_bound](../../lean/Blueprint/TriangularBound.lean)
```

This illustrates the actual [bound card](../examples/mini-blueprint/cards/math/triangular-bound.md); the relative links in the sample are relative to that card, not this reference.

## Fields and sections

- `kind` is required on every card. A math card of kind `theorem`, `proposition`, `lemma`, or `corollary` must have nonempty `## Assumptions`, `## Statement` and `## Proof`. An `assumption` card requires `status: assumed`, Assumptions and Statement, with Proof optional. Use `kind: setting` for definitions/setup; state semantics and assumptions explicitly even where the structural checker does not require them.
- For `setting` and `definition`, strict review needs explicit assumptions and semantics. A `## Construction` or `## Definition` section can supply the statement. Keep proof material in a separate section.
- `formalize: deferred` marks work intentionally postponed. It does not make the target dependency closure complete.
- Use a meaningful H1 title. Any math card with a `## Lean` section must include a line of the exact form `Coverage: full.`, `Coverage: partial.`, `Coverage: input.`, or `Coverage: setting.` and at least one valid declaration link.

| Coverage | Meaning |
| --- | --- |
| `full` | All intended mathematical content formalized, under the explicitly stated assumptions. |
| `partial` | Validated subset only; list missing content in the card. |
| `input` | Assumed input, represented explicitly rather than claimed proved. |
| `setting` | Setup/definitions and any linked basic facts. |

No Lean section is reported as `open`; it is not a fifth valid Coverage value.

## Links and sources

Use relative Markdown links to dependency cards. Local links are resolved against the linking file's directory; the card checker requires them to refer to existing files inside the blueprint root (external URLs and pure anchors are not checked). For Lean links, use the qualified declaration as link text and its actual source `.lean` file under the configured library source directory as the destination. An in-text link with a descriptive multi-word label can refer to an existing library file. It contributes no declaration. The verifier checks origin and axioms.

Register explicit input provenance, exact statement/scope and corresponding declaration in `Literature.md` in the Lean directory (or configured alternative). Use an H2 heading containing the card ID for reliable briefing/auditing. See the [input register](../examples/mini-blueprint/lean/Literature.md) and [assumption card](../examples/mini-blueprint/cards/math/closed-form-input.md). Never introduce an unjustified global axiom.

## Target/claim cards

Put target cards in configured target directories (e.g. `cards/claims`), with `kind: claim` and links to supporting cards. No Lean coverage section is required for a claim outside the math directory. The coverage report traverses internal card links transitively and counts math dependencies; `partial` and open dependencies remain incomplete even when deferred. Inputs and settings count as covered dependencies, not independent proofs of the target. See the [growth claim](../examples/mini-blueprint/cards/claims/growth-claim.md).
