---
kind: setting
---
# Triangular numbers

## Assumptions
Natural numbers.

## Statement
Define tri(0) = 0 and tri(n+1) = tri(n) + (n+1). Both recurrence equations hold definitionally.

## Lean
Coverage: setting.

- [Blueprint.tri](../../lean/Blueprint/Triangular.lean)
- [Blueprint.tri_zero](../../lean/Blueprint/Triangular.lean)
- [Blueprint.tri_succ](../../lean/Blueprint/Triangular.lean)
