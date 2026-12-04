namespace AuditDemo

structure VacuousInput where
  n : Nat
  lower : 1 ≤ n
  upper : n < 1

theorem vacuous_bound (input : VacuousInput) : input.n ≤ 5 := by
  have h := input.lower
  have h' := input.upper
  omega

end AuditDemo
