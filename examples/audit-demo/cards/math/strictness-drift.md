---
kind: theorem
---
# Strictness drift

## Assumptions
Natural numbers, including zero.

## Statement
For every natural n, n < n + n.

## Proof
Use nonnegativity of n to compare n with n + n.

## Lean
Coverage: full.

- [AuditDemo.weak_bound](../../lean/AuditDemo/StrictnessDrift.lean)
