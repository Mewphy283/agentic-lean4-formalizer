import Yoneda.Categories

namespace Yoneda

def homFunctor (C : SmallCat) (A : C.Obj) : FunctorToType C where
  obj X := C.Hom A X
  map f g := C.comp g f
  map_id _ g := C.comp_id g
  map_comp f g x := (C.comp_assoc x f g).symm

def homFunctorMap {C : SmallCat} {A B : C.Obj} (h : C.Hom B A) :
    NatTrans (homFunctor C A) (homFunctor C B) where
  app _ g := C.comp h g
  naturality f g := (C.comp_assoc h g f).symm

end Yoneda
