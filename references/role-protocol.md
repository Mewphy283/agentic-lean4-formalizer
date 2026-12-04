# Role protocol (Option A)

The Orchestrator controls writes and acceptance. Drafter creates skeletons and fills easy proof goals; Prover proposes patches for stuck goals or Fix Specs. The Auditor remains strictly read-only, in a separate fresh session with independent configuration. Native subagents must observe the same contracts and host-level access restrictions as configured backends.

## Handoff artifacts

| File | Producer → consumer | Content |
| --- | --- | --- |
| `spec.md` | Orchestrator → Drafter | ≤50 lines, exact intended signatures, assumptions, semantics, imports/hints, coverage and exclusions. This length is a workflow requirement, not a parser constraint. |
| `stuck.md` | Worker → Prover | `# Proof escalation handoff`, one `## Target: <name>` per stuck target, Goal, Last error, fenced Lean source context (possibly folded), or an unhandled-placeholder notice. |
| `prover.md` | Prover runner → Orchestrator | One or more `## Candidate N` proposals; review, apply and mechanically verify locally. |
| `audit_bundle.md` | Bundle generator → Auditor | Checklist, card Assumptions/Statement/Lean links and matching literature, linked theorem/lemma/instance signatures, definitions and available expanded types. No Markdown Proof section or theorem proof body is intentionally included; review heuristic extraction before sharing. |
| `audit_report.md` | Auditor runner → Orchestrator | Role/independence frontmatter, findings and Fix Specs, final JSON verdict. No source changes. |
| `audit_bundle.canary.json` | Generator → Orchestrator/runner only | Private scoring metadata for the injected defective card. Never send to Auditor. |

The worker writes a stuck handoff only when it has unresolved placeholders and reaches export; draft/initial-check failures can occur earlier. Use newly generated artifacts for each round, not stale files.

## Auditor verdict

Markdown analysis should identify each card/defect, quote relevant evidence, state why it is inconsistent, and provide a concrete Fix Spec describing the required correction and acceptance test (not a patch). End with exactly one fenced JSON block, with no trailing prose:

```json
{
  "verdict": "CRITICAL",
  "findings": [
    {
      "card": "vacuous-structure",
      "verdict": "CRITICAL",
      "defect": "Contradictory input fields make the hypothesis unsatisfiable.",
      "changes_statement": false
    }
  ]
}
```

The four allowed verdicts are `PASS`, `MINOR`, `CRITICAL`, `needs-human`. Overall verdict and findings array are required; findings may be empty on PASS. Each finding requires a string card ID, allowed verdict, string defect and Boolean changes_statement. `MINOR` is the minimum for truncated definition evidence; `CRITICAL` indicates a blocking mismatch repairable without altering the mathematical card. If the Assumptions or Statement must change, set `changes_statement: true` and `needs-human`. The runner normalizes such findings and overall verdict to `needs-human` regardless of the proposed severity; overall severity cannot be lower than findings. The Orchestrator pauses until the human author approves. Only Prover/Orchestrator can apply authorized fixes; repeat mechanical verification and fresh signature-only audit.

## Canary protocol

`audit_bundle.py --canary` takes a separate card file or a blueprint directory containing eligible metadata (first eligible card in sorted order). It appends the card to the bundle without marking it as the canary. Input metadata can be a same-stem JSON file, `canary-meta.json` alongside the card or in its blueprint root, or a card `expected_defect:` line. Prefer the separate JSON source to avoid leaking scoring hints. The output sidecar defaults to the bundle path with suffix `.canary.json`, or use `--canary-meta FILE`.

```json
{
  "card": "input-scope-drift",
  "expected_defect": "input scope drift"
}
```

`expected_defect` may be a string or a list of required substrings. Give the sidecar only to `run_role.py --canary-meta` for local scoring: a matching card ID, non-PASS finding and all expected substrings (case-insensitive) count as detected. A missed canary exits 1; an otherwise valid audit exits 0 even with blocking verdicts. Inspect report contents and distinguish actual-card findings from canary findings. Vary canaries; detection is not a general accuracy guarantee.

## Ledger schema

`.formalizer/ledger.jsonl`: JSON Lines with only allowlisted scalar fields (string, number, Boolean or null); absent values need not be present. Example:

```json
{"ts":"2026-12-01T12:00:00+00:00","card":"triangular-bound","stage":"escalation","role":"prover","backend":"mock","model":"mock-prover","outcome":"candidate","rounds":1,"tokens":0,"elapsed_s":0.2}
```

| Fields | Meaning |
| --- | --- |
| `ts` | UTC timestamp, ISO 8601 |
| `card`, `module`, `target` | Optional identifiers of work item, source module and proof target |
| `stage`, `role`, `backend`, `model` | Workflow stage, actor and selected backend/identifier |
| `outcome`, `rounds`, `tokens`, `elapsed_s` | Recorded result, attempts, reported token usage, elapsed seconds |
| `independence` | Audit identifier separation: `independent` or `degraded` |

Typical stages are `draft`, `prescreen`, `fill`, `card`, `escalation`, `audit`, `canary`. CLI backends have no reported token usage (recorded as zero); mock usage is estimated. Candidate outcomes are not proof closures. Do not store prompts, credentials, code or findings in metadata identifiers. Use `--no-ledger` for opt-out and `coverage_audit.py --ledger` for sanitized aggregation. Some metrics require additional explicitly recorded closure/fix events; absent events cannot establish success.
