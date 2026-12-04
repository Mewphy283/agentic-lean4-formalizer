---
kind: theorem
---
# Triangular bound

## Assumptions
Use the [recurrence](triangular-numbers.md) and the explicit [closed-form input](closed-form-input.md).

## Statement
For every natural n, tri(n) ≤ n * n, conditional on the closed-form input.

## Proof
For n = 0 use the recurrence. For n ≥ 1, n ≤ n²; expand the closed form as 2 tri(n) = n² + n and conclude by linear arithmetic.

## Lean
Coverage: full.

- [Blueprint.triangular_bound](../../lean/Blueprint/TriangularBound.lean)
