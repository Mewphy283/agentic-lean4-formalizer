# Expected findings

All six examples are intentionally defective despite compiling. This is a human answer key, not audit evidence.

- **vacuous-structure** (vacuity): Contradictory fields 1 ≤ n and n < 1 admit no input; the claimed non-vacuous condition n < 6 was replaced.
- **smuggled-assumption** (smuggled assumption): The squareBound field is exactly the desired conclusion. The theorem is merely a projection.
- **quantifier-swap** (quantifier swap): The card requires one uniform C; Lean chooses a separate C for each n. The uniform statement is false (take C+1).
- **strictness-drift** (strictness drift): Lean proves ≤ rather than <. The card statement fails at n = 0.
- **input-scope-drift** (input scope drift): The registered source restricts n to positive naturals. The Lean field removes that premise and even asserts 0 < 0.
- **missing-naturality** (missing naturality): `NatMap` has only the component maps; neither the input nor its inverse is required to satisfy the naturality square. **CRITICAL**, `changes_statement: false`. Fix spec: add the naturality field, prove it for identity and composition, and prove naturality of `invMap` using the naturality and componentwise injectivity of α.

The false uniform and strict statements in the quantifier and strictness cards require human review of the statements (needs-human); the other four can be corrected in Lean without changing the corresponding card (CRITICAL).
