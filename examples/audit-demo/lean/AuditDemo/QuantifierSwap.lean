namespace AuditDemo

theorem pointwise_bound : ∀ n : Nat, ∃ C : Nat, n ≤ C := by
  intro n
  exact ⟨n, Nat.le_refl n⟩

end AuditDemo
