namespace AuditDemo

structure SimpleCat where
  Obj : Type
  Hom : Obj → Obj → Type
  id : ∀ X, Hom X X
  comp : ∀ {X Y Z}, Hom X Y → Hom Y Z → Hom X Z
  id_comp : ∀ {X Y} (f : Hom X Y), comp (id X) f = f
  comp_id : ∀ {X Y} (f : Hom X Y), comp f (id Y) = f
  comp_assoc : ∀ {W X Y Z} (f : Hom W X) (g : Hom X Y) (h : Hom Y Z),
    comp (comp f g) h = comp f (comp g h)

structure SimpleFunctor (C : SimpleCat) where
  obj : C.Obj → Type
  map : ∀ {X Y}, C.Hom X Y → obj X → obj Y
  map_id : ∀ X (x : obj X), map (C.id X) x = x
  map_comp : ∀ {X Y Z} (f : C.Hom X Y) (g : C.Hom Y Z) (x : obj X),
    map (C.comp f g) x = map g (map f x)

structure NatMap {C : SimpleCat} (F G : SimpleFunctor C) where
  app : ∀ X, F.obj X → G.obj X

def NatMap.id {C : SimpleCat} (F : SimpleFunctor C) : NatMap F F where
  app _ x := x

def NatMap.comp {C : SimpleCat} {F G H : SimpleFunctor C}
    (α : NatMap F G) (β : NatMap G H) : NatMap F H where
  app X x := β.app X (α.app X x)

theorem NatMap.ext {C : SimpleCat} {F G : SimpleFunctor C}
    {α β : NatMap F G} (h : ∀ X x, α.app X x = β.app X x) : α = β := by
  cases α
  cases β
  congr
  funext X x
  exact h X x

def ComponentwiseBijective {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) : Prop :=
  ∀ X, (∀ x y, α.app X x = α.app X y → x = y) ∧
    (∀ y, ∃ x, α.app X x = y)

noncomputable def invMap {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) (h : ComponentwiseBijective α) : NatMap G F where
  app X y := Classical.choose ((h X).2 y)

theorem invMap_left_inv {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) (h : ComponentwiseBijective α) :
    NatMap.comp α (invMap α h) = NatMap.id F := by
  apply NatMap.ext
  intro X x
  exact (h X).1 _ _ (Classical.choose_spec ((h X).2 (α.app X x)))

theorem invMap_right_inv {C : SimpleCat} {F G : SimpleFunctor C}
    (α : NatMap F G) (h : ComponentwiseBijective α) :
    NatMap.comp (invMap α h) α = NatMap.id G := by
  apply NatMap.ext
  intro X y
  exact Classical.choose_spec ((h X).2 y)

end AuditDemo
