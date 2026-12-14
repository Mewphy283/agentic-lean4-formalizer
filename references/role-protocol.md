# Role protocol (Option A)

The Orchestrator controls writes and acceptance. Drafter creates skeletons and fills easy proof goals; Prover proposes patches for stuck goals or Fix Specs. The Auditor remains strictly read-only, in a separate fresh session with independent configuration. Native subagents must observe the same contracts and host-level access restrictions as configured backends.

## Handoff artifacts

| File | Producer → consumer | Content |
| --- | --- | --- |
| `spec.md` | Orchestrator → Drafter | Concise intended signatures, assumptions, semantics, imports, coverage and exclusions. |
| `stuck.md` | Worker → Prover | `# Proof escalation handoff`, one `## Target: <name>` per stuck target, Goal, Last error, fenced Lean source context (possibly folded), or an unhandled-placeholder notice. |
| `prover.md` | Prover runner → Orchestrator | One or more `## Candidate N` proposals; review, apply and mechanically verify locally. |
| `audit_bundle.md` | Bundle generator → Auditor | Checklist, card Assumptions/Statement/Lean links and matching literature, linked theorem/lemma/instance signatures, definitions and available expanded types. No Markdown Proof section or theorem proof body is intentionally included; review heuristic extraction before sharing. |
| `audit_report.md` | Auditor runner → Orchestrator | Role/independence frontmatter, findings and Fix Specs, final JSON verdict. No source changes. |
| `audit_bundle.canary.json` | Generator → Orchestrator/runner only | Private scoring metadata for the injected defective card. Never send to Auditor. |

With `--export-stuck` the worker also reports failed drafts and invalid inputs. Use a fresh path for every handoff and audit decision. Check the request ID, rejected fragment and diagnostic together. See [delivery and repair checks](verification.md) for isolated replay, solver identity checks, separate follow-up verdicts and the private evidence directory.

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

The four allowed verdicts are `PASS`, `MINOR`, `CRITICAL`, `needs-human`. Overall verdict and findings array are required; findings may be empty on PASS. Each finding requires a string card ID, allowed verdict, string defect and Boolean changes_statement. `MINOR` is the minimum for truncated definition evidence; `CRITICAL` indicates a blocking mismatch repairable without altering the mathematical card. If the Assumptions or Statement must change, set `changes_statement: true` and `needs-human`. The runner normalizes such findings and overall verdict to `needs-human` regardless of the proposed severity; overall severity cannot be lower than findings. Pause only the affected mathematical change until the author approves. Only Prover/Orchestrator can apply authorized fixes; repeat mechanical verification and fresh signature-only audit.

## Canary protocol

Use a canary for calibration or a project that requests it. Keep it separate from routine proof work.

`audit_bundle.py --canary` takes a separate card file or a blueprint directory containing eligible metadata (first eligible card in sorted order). It appends the card to the bundle without marking it as the canary. Input metadata can be a same-stem JSON file, `canary-meta.json` alongside the card or in its blueprint root, or a card `expected_defect:` line. Prefer the separate JSON source to avoid leaking scoring hints. The output sidecar defaults to the bundle path with suffix `.canary.json`, or use `--canary-meta FILE`.

```json
{
  "card": "input-scope-drift",
  "expected_defect": "input scope drift"
}
```

`expected_defect` may be a string or a list of required substrings. Give the sidecar only to `run_role.py --canary-meta` for local scoring: a matching card ID, non-PASS finding and all expected substrings (case-insensitive) count as detected. A missed canary exits 1; an otherwise valid audit exits 0 even with blocking verdicts. Inspect report contents and distinguish actual-card findings from canary findings. Vary canaries; detection is not a general accuracy guarantee.

## Ledger schema

For collection, use the [run procedure](collection.md). The scoped ledger at `.formalizer/runs/ID/ledger.jsonl` keys each observation by `run_id` and `event_id`. Only `call` and `host` rows contribute to visible usage. A worker or audit `result` can have several associated attempts linked by `parent_id`. `usage_status` distinguishes known totals, partial readings, unknown usage and inapplicable measurements. Always check component coverage separately. The following schema describes the compatibility ledger.

`.formalizer/ledger.jsonl` stores one metadata object per line. Fields are optional and scalar, except that `cards` can hold a list of card IDs.

```json
{"ts":"2026-12-01T12:00:00+00:00","card":"triangular-bound","stage":"escalation","role":"prover","backend":"mock","model":"mock-prover","outcome":"candidate","rounds":1,"tokens":0,"elapsed_s":0.2}
```

| Fields | Meaning |
| --- | --- |
| `ts` | UTC timestamp, ISO 8601 |
| `card`, `module`, `target` | Optional identifiers of work item, source module and proof target |
| `cards` | Distinct card IDs in a batch. A single ID supplied via `--cards` also populates an unset `card`. |
| `stage`, `role`, `backend`, `model`, `reasoning_effort` | Stage, actor, backend, model and optional requested effort. For CLI dispatch this reflects the resolved argument slot. External record-only values are supplied by the caller. Confirm actual settings independently. |
| `outcome`, `rounds`, `tokens`, `elapsed_s` | Recorded result, attempts, reported token usage, elapsed seconds |
| `prompt_tokens`, `completion_tokens`, `cached_tokens`, `reasoning_tokens` | Input and output counts with cached and reasoning subsets. Run observations use null for missing fields. Legacy rows may contain unverified zeros. |
| `independence` | Audit identifier separation: `independent`, `unknown` without contributor evidence, or `degraded` for an override |

Use `run_role.py --record-only` to log an externally executed role. Supply only identifiers, outcomes and measurements, or pass `--from-transcript FILE` (with optional `--transcript-format auto|antigravity|claude-code|codex`, `--since`, `--until`, `--max-step-gap`, and `--dry-run`) to extract normalized token usage grouped by `(model, reasoning_effort)` directly from a host session JSONL log. The caller supplies any independence label for external work. Use `--tokens` for the reported total when supplying manual counts.

In `coverage_audit.py --by-card`, runs count ledger rows for each role. Every attributed card receives the event and its rounds. Each card in a batch audit receives the overall verdict, a `batch_audits` count and any batch canary result. Batch elapsed time and each token count are divided evenly across the distinct IDs in `card` and `cards`. Earlier IDs receive any leftover whole tokens. Global token and verdict totals count each event once.

Worker times cover each draft, prescreen or fill step, including its retries. The `card` closure marker contributes zero elapsed time in reports, including for older ledgers. Older step rows retain their originally recorded times.

Typical stages are `draft`, `prescreen`, `fill`, `card`, `escalation`, `audit`, `canary`. Plain CLI text carries no usage receipt. Mock estimates are excluded from measured usage. Candidate outcomes do not establish proof closure. Keep prompts, credentials, code and findings out of identifiers. Use `--no-ledger` for opt-out and `coverage_audit.py --ledger` for aggregation. Missing events cannot establish success.
