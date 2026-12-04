---
kind: theorem
---
# Inverse of a componentwise bijective natural transformation

## Assumptions
Let C be a small category and F, G : C → Type covariant functors.
Let α : F ⇒ G be a natural transformation whose component at each
object X is a bijection.

## Statement
The componentwise inverses of α form a natural transformation β : G ⇒ F
such that β ∘ α = id_F and α ∘ β = id_G.

## Proof
Invert each component. For a morphism f : X → Y and y in G(X),
apply the injective component α_Y to both sides of the inverse
naturality square. They agree by the naturality of α and the component
inverse identities. The two composition identities hold componentwise.

## Lean
Coverage: full.

- [AuditDemo.SimpleCat](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.SimpleFunctor](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.NatMap](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.NatMap.id](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.NatMap.comp](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.NatMap.ext](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.ComponentwiseBijective](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.invMap](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.invMap_left_inv](../../lean/AuditDemo/MissingNaturality.lean)
- [AuditDemo.invMap_right_inv](../../lean/AuditDemo/MissingNaturality.lean)
