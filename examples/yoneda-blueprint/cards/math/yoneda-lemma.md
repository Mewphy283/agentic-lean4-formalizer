---
kind: theorem
---
# Yoneda lemma

## Assumptions
Let C be a small category, A an object and F a covariant functor C → Type,
using the [category definitions](categories-and-functors.md) and
[representable functor](representable-functor.md) H_A.

## Statement
Evaluation at id_A gives a bijection Nat(H_A, F) ↔ F(A). Its inverse
sends x to the transformation with component f ↦ F(f)(x).
The bijection is natural in F and A:

- For η : F → G, evaluating η ∘ α gives η_A applied to the evaluation of α.
- For h : B → A and α : H_B → F, evaluating α ∘ H(h) at id_A gives
  F(h) applied to the evaluation of α at id_B, where H(h) : H_A → H_B.

## Proof
The inverse is natural by functoriality. Naturality of α at f : A → X,
applied to id_A, recovers α_X(f). The other inverse law is the functor
identity law. Naturality in F follows by evaluation, and naturality in A
follows from the naturality square at h and the category unit laws.

## Lean
Coverage: full.

- [Yoneda.yonedaTo](../../lean/Yoneda/YonedaLemma.lean)
- [Yoneda.yonedaFrom](../../lean/Yoneda/YonedaLemma.lean)
- [Yoneda.yoneda_left_inv](../../lean/Yoneda/YonedaLemma.lean)
- [Yoneda.yoneda_right_inv](../../lean/Yoneda/YonedaLemma.lean)
- [Yoneda.yonedaTo_natural_F](../../lean/Yoneda/YonedaLemma.lean)
- [Yoneda.yonedaTo_natural_A](../../lean/Yoneda/YonedaLemma.lean)
