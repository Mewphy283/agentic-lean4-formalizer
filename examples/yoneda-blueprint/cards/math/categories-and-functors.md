---
kind: setting
---
# Categories, functors and natural transformations

## Assumptions
Objects, hom-types and functor values lie in Lean's `Type`.

## Statement
A small category has identities and associative composition with both unit laws.
Write `comp f g` for first f, then g. A covariant functor to Type preserves
identities and composition. A natural transformation has component maps
satisfying the naturality square for every morphism and every element.
Transformations are equal if their components agree pointwise, and their
componentwise composition is again natural.

## Lean
Coverage: setting.

- [Yoneda.SmallCat](../../lean/Yoneda/Categories.lean)
- [Yoneda.FunctorToType](../../lean/Yoneda/Categories.lean)
- [Yoneda.NatTrans](../../lean/Yoneda/Categories.lean)
- [Yoneda.NatTrans.ext](../../lean/Yoneda/Categories.lean)
- [Yoneda.NatTrans.comp](../../lean/Yoneda/Categories.lean)
