---
kind: assumption
status: assumed
---
# Closed-form input

## Assumptions
Use the [triangular number recurrence](triangular-numbers.md).

## Statement
Assume for every natural n that 2 * tri(n) = n * (n+1). The input is explicit, not proved here. As a corollary, tri(1) = 1.

## Proof
Substitute n = 1 into the input and simplify.

## Lean
Coverage: input.

- [Blueprint.ClosedFormInput](../../lean/Blueprint/ClosedFormInput.lean)
- [Blueprint.closed_form_one](../../lean/Blueprint/ClosedFormInput.lean)
