import Blueprint.Triangular

namespace Blueprint

structure ClosedFormInput where
  formula : ∀ n : Nat, 2 * tri n = n * (n + 1)

theorem closed_form_one (input : ClosedFormInput) : tri 1 = 1 := by
  have h := input.formula 1
  omega

end Blueprint
