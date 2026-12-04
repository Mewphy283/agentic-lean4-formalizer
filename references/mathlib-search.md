# Finding Mathlib declarations

Use the project's pinned Lean and Mathlib versions. Confirm imports and names in Lean rather than relying on recalled names or generating speculative lemmas.

1. Inspect the goal and local hypotheses. Try `exact?` for a direct proof, or `apply?` for a suitable lemma/application; read Lean's suggestions and check the resulting proof.
2. Use `#check Namespace.lemma` to confirm the type, `#check @Namespace.lemma` to expose implicit binders and instance arguments, and `#print Namespace.definition` to inspect definitions when necessary. For example, `#check Nat.add_comm` checks an ordinary core declaration.
3. Search by namespace, operation names and familiar lemma suffixes: `_comm`, `_assoc`, `_iff`, `_le`; names are conventions, not guarantees.
4. Ask the local briefing tool for compact source signatures, not proof bodies:

```sh
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound --mathlib-query add_comm mul_le --hints-out hints.lean
```

This command searches `.lake/packages/mathlib/Mathlib` beneath the configured Lean directory when that checkout exists. The bundled example intentionally has no Mathlib dependency, so only local card/declaration hints are returned there. For a real Mathlib project, substitute its root. Search is literal signature-based (with optional ripgrep when present, Python fallback otherwise), capped per query; empty output is not evidence that no theorem exists.

Confirm the declaration's import, argument order, typeclass constraints and exact proposition in the pinned environment. Avoid weakening the target or importing an assumed result merely to make a tactic pass.
