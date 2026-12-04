import Blueprint.ClosedFormInput

namespace Blueprint

theorem triangular_bound (input : ClosedFormInput) (n : Nat) : tri n ≤ n * n := by
  cases n with
  | zero => exact Nat.le_of_eq tri_zero
  | succ k =>
    have h := input.formula (k + 1)
    have hk : k + 1 ≤ (k + 1) * (k + 1) := by
      calc
        k + 1 = (k + 1) * 1 := (Nat.mul_one _).symm
        _ ≤ (k + 1) * (k + 1) := Nat.mul_le_mul_left _ (by omega)
    rw [Nat.mul_add, Nat.mul_one] at h
    omega

end Blueprint
