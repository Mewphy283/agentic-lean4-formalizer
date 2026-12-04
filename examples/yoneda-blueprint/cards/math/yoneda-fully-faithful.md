---
kind: corollary
---
# Fully faithful covariant Yoneda embedding

## Assumptions
Use the [representable functors](representable-functor.md) and the
[Yoneda lemma](yoneda-lemma.md).

## Statement
The covariant representable construction (from C opposite to the
functor category [C, Type]) is fully faithful: for every A and B,
precomposition induces a bijection Hom(B, A) ↔ Nat(H_A, H_B).
Its inverse evaluates a transformation at id_A.

## Proof
Specialize the Yoneda lemma to F = H_B. Its inverse is precomposition
and both inverse identities follow from the lemma.

## Lean
Coverage: full.

- [Yoneda.yonedaEmbedding_left_inv](../../lean/Yoneda/FullyFaithful.lean)
- [Yoneda.yonedaEmbedding_right_inv](../../lean/Yoneda/FullyFaithful.lean)
