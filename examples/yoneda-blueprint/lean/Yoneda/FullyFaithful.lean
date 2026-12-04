import Yoneda.YonedaLemma

namespace Yoneda

theorem yonedaEmbedding_left_inv {C : SmallCat} {A B : C.Obj}
    (α : NatTrans (homFunctor C A) (homFunctor C B)) :
    homFunctorMap (yonedaTo α) = α :=
  yoneda_left_inv α

theorem yonedaEmbedding_right_inv {C : SmallCat} {A B : C.Obj}
    (h : C.Hom B A) : yonedaTo (homFunctorMap h) = h :=
  yoneda_right_inv (F := homFunctor C B) h

end Yoneda
