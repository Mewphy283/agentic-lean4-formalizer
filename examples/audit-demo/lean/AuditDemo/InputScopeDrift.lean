namespace AuditDemo

structure PositiveInput where
  positive : ∀ n : Nat, 0 < n

theorem input_at_one (input : PositiveInput) : 0 < 1 :=
  input.positive 1

end AuditDemo
