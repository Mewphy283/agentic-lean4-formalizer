import Yoneda.Representable

namespace Yoneda

def yonedaTo {C : SmallCat} {A : C.Obj} {F : FunctorToType C}
    (α : NatTrans (homFunctor C A) F) : F.obj A :=
  α.app A (C.id A)

def yonedaFrom {C : SmallCat} {A : C.Obj} {F : FunctorToType C}
    (x : F.obj A) : NatTrans (homFunctor C A) F where
  app _ f := F.map f x
  naturality f g := F.map_comp g f x

theorem yoneda_left_inv {C : SmallCat} {A : C.Obj} {F : FunctorToType C}
    (α : NatTrans (homFunctor C A) F) : yonedaFrom (yonedaTo α) = α := by
  apply NatTrans.ext
  intro X f
  have h := α.naturality f (C.id A)
  calc
    (yonedaFrom (yonedaTo α)).app X f = α.app X (C.comp (C.id A) f) := h.symm
    _ = α.app X f := congrArg (α.app X) (C.id_comp f)

theorem yoneda_right_inv {C : SmallCat} {A : C.Obj} {F : FunctorToType C}
    (x : F.obj A) : yonedaTo (yonedaFrom x) = x :=
  F.map_id A x

theorem yonedaTo_natural_F {C : SmallCat} {A : C.Obj} {F G : FunctorToType C}
    (α : NatTrans (homFunctor C A) F) (η : NatTrans F G) :
    yonedaTo (NatTrans.comp α η) = η.app A (yonedaTo α) :=
  rfl

theorem yonedaTo_natural_A {C : SmallCat} {A B : C.Obj} {F : FunctorToType C}
    (h : C.Hom B A) (α : NatTrans (homFunctor C B) F) :
    yonedaTo (NatTrans.comp (homFunctorMap h) α) = F.map h (yonedaTo α) := by
  have hn := α.naturality h (C.id B)
  calc
    yonedaTo (NatTrans.comp (homFunctorMap h) α) = α.app A h :=
      congrArg (α.app A) (C.comp_id h)
    _ = α.app A (C.comp (C.id B) h) :=
      congrArg (α.app A) (C.id_comp h).symm
    _ = F.map h (yonedaTo α) := hn

end Yoneda
