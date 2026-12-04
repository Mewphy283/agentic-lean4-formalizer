namespace Yoneda

structure SmallCat where
  Obj : Type
  Hom : Obj → Obj → Type
  id : ∀ X, Hom X X
  -- comp f g means first f, then g.
  comp : ∀ {X Y Z}, Hom X Y → Hom Y Z → Hom X Z
  id_comp : ∀ {X Y} (f : Hom X Y), comp (id X) f = f
  comp_id : ∀ {X Y} (f : Hom X Y), comp f (id Y) = f
  comp_assoc : ∀ {W X Y Z} (f : Hom W X) (g : Hom X Y) (h : Hom Y Z),
    comp (comp f g) h = comp f (comp g h)

structure FunctorToType (C : SmallCat) where
  obj : C.Obj → Type
  map : ∀ {X Y}, C.Hom X Y → obj X → obj Y
  map_id : ∀ X (x : obj X), map (C.id X) x = x
  map_comp : ∀ {X Y Z} (f : C.Hom X Y) (g : C.Hom Y Z) (x : obj X),
    map (C.comp f g) x = map g (map f x)

structure NatTrans {C : SmallCat} (F G : FunctorToType C) where
  app : ∀ X, F.obj X → G.obj X
  naturality : ∀ {X Y} (f : C.Hom X Y) (x : F.obj X),
    app Y (F.map f x) = G.map f (app X x)

theorem NatTrans.ext {C : SmallCat} {F G : FunctorToType C}
    {α β : NatTrans F G} (h : ∀ X x, α.app X x = β.app X x) : α = β := by
  cases α
  cases β
  congr
  funext X x
  exact h X x

def NatTrans.comp {C : SmallCat} {F G H : FunctorToType C}
    (α : NatTrans F G) (β : NatTrans G H) : NatTrans F H where
  app X x := β.app X (α.app X x)
  naturality f x := by
    rw [α.naturality, β.naturality]

end Yoneda
