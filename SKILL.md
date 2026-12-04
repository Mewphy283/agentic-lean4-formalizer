---
name: agentic-lean4-formalizer
description: Formalize Markdown blueprint cards in Lean 4 through scoped drafting, proof escalation, mechanical verification, and independent read-only signature audits.
---

# Agent operating manual

[简体中文](SKILL.zh-CN.md)

Use this with any coding/research Orchestrator. Consult the [card format](references/card-format.md), [role protocol](references/role-protocol.md), and [configuration](docs/configuration.md). The commands below run from the repository root; the bundled example paths are concrete and should be replaced consistently for your own blueprint.

## Non-negotiable boundaries (Option A)

- The Orchestrator owns the mathematical intent, dependency ordering, and acceptance. Drafter and Prover may share a session if necessary; Auditor must be separate, fresh and strictly read-only, with distinct configured model identifiers and no source-edit access.
- Auditor receives only a signature bundle, not proof bodies, patch history, or canary answer key. It diagnoses and returns Fix Specs; it never writes Lean code. Enforce read-only permissions externally. Prefer cross-family/provider auditing.
- Any Fix Spec changing a card's Assumptions or Statement (including weakening or strengthening) must be marked `changes_statement: true` / `needs-human`. Pause that change until the author explicitly approves it; do not ask another agent to bypass the gate.
- Never invent assumptions or treat literature input as proved. If a deep proof remains unresolved, retain only the validated subset as `partial` or escalate to a human; never have the Auditor prove or patch it. A passing build is not a faithfulness verdict.
- Lean may execute code at compile time. Run untrusted generated Lean and dependencies in an actual sandbox/container/VM; forbidden-token lint is not isolation.

## Workflow

### 1. Scope and prioritize

```sh
python scripts/coverage_audit.py --root examples/mini-blueprint --show-core
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound --hints-out hints.lean
```

Follow the target dependency closure; prioritize upstream core `partial`/open cards before downstream claims. Respect deferred cards and document any conditional inputs. Review the brief, direct linked declarations, and registered literature. For a larger local search see [Mathlib search](references/mathlib-search.md).

### 2. Specify and draft

Write a compact `spec.md` (at most 50 lines): intended declaration signatures, assumptions, definition semantics, dependency/import hints, expected coverage and explicit exclusions. Do not silently revise math. For this executable exercise use the one-line spec:

```lean
theorem add_zero_test (n : Nat) : n + 0 = n
```

Save that line in `spec.md`, then run:

```sh
python scripts/lean_worker.py --root examples/mini-blueprint --role drafter --mode draft --spec spec.md --file Draft.lean --write
python scripts/lean_worker.py --root examples/mini-blueprint --role drafter --mode fill --file Draft.lean --write --export-stuck stuck.md
```

On real work, pass the selected card ID with `--card` and reuse appropriate hints with `--hints hints.lean`. Draft validates the skeleton (temporary `sorry` permitted); fill tries zero-token local tactics before bounded candidate rounds. `--write` can retain checked partial progress even on exit 1; review the file, don't import placeholders into the accepted library. No handoff is guaranteed if drafting or initial elaboration fails.

### 3. Escalate stuck goals

The mini practice fixture deliberately exercises the failure path; first run the mini strict verification in step 4 to build its imports. Copy it instead of changing the fixture:

```sh
python -c "import shutil; shutil.copyfile('examples/mini-blueprint/lean/Blueprint/Practice.lean', 'Practice.lean')"
python scripts/lean_worker.py --root examples/mini-blueprint --role drafter --mode fill --file Practice.lean --write --n 1 --rounds 2 --export-stuck stuck.md
```

In the default mock configuration the second command returns 1 and writes the handoff. Only if a handoff exists for the current run, escalate:

```sh
python scripts/run_role.py --root examples/mini-blueprint --role prover --input stuck.md --out prover.md
```

Or use the Orchestrator's native subagent tool under the [role protocol](references/role-protocol.md). The configured runner collects proposals from the escalation list; it does not select or apply a Lean-verified patch. Review the candidate and apply it locally without changing statements. Verify and record remaining gaps.

### 4. Mechanical verification

For real work, import accepted modules from the library root, update card declaration links and coverage honestly, then run both checks:

```sh
python scripts/verify.py --root examples/mini-blueprint --strict
python scripts/check_cards.py --root examples/mini-blueprint
```

The verifier builds, checks declaration origin and transitive axiom whitelists, and rejects build warnings about `sorry` in strict mode. Optional host-only hooks (trusted config only):

```sh
python scripts/verify.py --root examples/mini-blueprint --strict --hooks
```

### 5. Audit every 3–5 cards

Run fresh signature-only review after mechanical checks. Example with three cards and a separate deliberately defective canary:

```sh
python scripts/audit_bundle.py --root examples/mini-blueprint triangular-numbers closed-form-input triangular-bound --out audit_bundle.md --canary examples/audit-demo
python scripts/run_role.py --root examples/mini-blueprint --role auditor --input audit_bundle.md --out audit_report.md --canary-meta audit_bundle.canary.json
```

The sidecar stays with the Orchestrator; it is never audit evidence. The Auditor must check non-vacuity, definitions, strength/quantifiers, input honesty and wiring. Require at least `MINOR` for any truncated definition; supply additional signature/definition evidence as needed. Mock reports exercise plumbing only. On real work use an actual independent Auditor, either via the runner or a fresh restricted native subagent following the same verdict and canary protocol.

Read the report even if exit status is 0. A missed canary (exit 1) invalidates confidence in that round. Separate injected defects from actual card findings; do not patch the canary. For `needs-human`, pause the affected mathematical change and obtain author approval. For statement-preserving fixes send the Fix Spec to the Prover, not the Auditor. Re-run step 4 and regenerate a fresh bundle from the modified sources; use a fresh independent session (rotate the canary when possible). Repeat until no unresolved blocking findings remain, or document unresolved `partial`/human work. Do not claim complete coverage based on a finite audit alone.

### 6. Report

```sh
python scripts/coverage_audit.py --root examples/mini-blueprint --ledger --json
```

Report actual coverage, dependency gaps, explicit inputs, mechanical validation, audit verdicts, canary outcomes and any degraded independence. Metadata is optional (`--no-ledger` on workers/runners); never infer an unrecorded event. See the [audit case study](docs/audit-case-study.md).
