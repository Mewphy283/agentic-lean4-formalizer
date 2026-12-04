---
kind: setting
---
# Covariant representable functors

## Assumptions
Use the [category and functor definitions](categories-and-functors.md).

## Statement
For each object A, the covariant representable functor H_A sends X to
Hom(A, X) and f : X → Y to postcomposition by f. Each h : B → A induces
a natural transformation H_A → H_B by precomposition with h.

## Lean
Coverage: setting.

- [Yoneda.homFunctor](../../lean/Yoneda/Representable.lean)
- [Yoneda.homFunctorMap](../../lean/Yoneda/Representable.lean)
