namespace AuditDemo

structure SquareInput where
  n : Nat
  upper : n ≤ 5
  squareBound : n * n ≤ 25

theorem square_bound (input : SquareInput) : input.n * input.n ≤ 25 :=
  input.squareBound

end AuditDemo
