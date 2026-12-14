---
name: agentic-lean4-formalizer
description: Draft and repair Lean 4 proofs for Markdown blueprint cards, verify a selected card, or prepare a formal delivery with independent signature review.
---

# Lean 4 blueprint work

[简体中文](SKILL.zh-CN.md)

Choose the requested scope. For ordinary edits or a local check use §1 alone. For formal delivery start §2 **before drafting**. Use §3 only for a measurement or calibration request. Commands run at the skill root. Replace the example project and card consistently.

Keep `formalizer.example.toml` beside the `scripts/` directory in portable copies. Lake writes build files, so use a copy for read-only requests.

Preserve assumptions and claims. Treat cited inputs as explicit dependencies. Pause only a proposed mathematical change for author approval (`needs-human`). Keep incomplete results `partial`. Lean can execute code while compiling. Isolate untrusted code and dependencies in a sandbox, container or VM.

## 1. Daily proof work

Read the selected card and relevant dependencies. Use [card format](references/card-format.md) when editing metadata. For a fixed statement, get a brief if useful. It includes proof excerpts. Independent discovery needs a separate approved question and an isolated workspace without prior solutions.

```sh
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound
python scripts/check_cards.py --root examples/mini-blueprint --card triangular-bound
python scripts/verify.py --root examples/mini-blueprint --card triangular-bound --strict
```

For an existing card, the last two commands check its structure, outgoing links, linked modules, declaration origins and transitive axioms. Lake builds their imports. Report the local scope, remaining gaps and assumed inputs. Stop here for a local check.

For a draft or repair work on a private copy. Before sending material, confirm the recipient, permissions and actual backend in [configuration](docs/configuration.md). Edit directly or use a worker within the agreed budget. For example, to fill an existing scratch file:

```sh
python scripts/lean_worker.py --root WORK --file Draft.lean --write --export-stuck NEW.md --max-calls 4
```

For a new skeleton add `--mode draft --spec spec.md --then-fill`. Keep imports fixed per invocation. Exit 1 can leave checked partial progress. Inspect the file and escalate only a current handoff per [role protocol](references/role-protocol.md). Use [symbol search](references/mathlib-search.md) or [repair checks](references/verification.md#repair) when needed.

## 2. Formal acceptance

Follow the [delivery procedure](references/verification.md). Freeze an author-approved contract with exact types, input sources and a downstream use before drafting. Save its digest separately. When ready, check card structure and run one pinned contract verification. It includes strict verification. Omit `--card` for integration.

Give only a screened strict signature bundle to a fresh, externally restricted read-only Auditor independent of every solver and substantive editor. Record contributor IDs even without measurement. The Auditor proposes fixes only. Inspect verdicts, resolve blockers and repeat verification and independent review after changes. Distinguish mechanical checks, independent review and mathematical scope. Mock, degraded and unknown independence cannot establish acceptance.

## 3. Experiments

For measured runs follow [collection](references/collection.md) from the start. For planted defects follow the [canary protocol](references/role-protocol.md#canary-protocol). Keep scoring keys, histories and receipts private. Report missing observations explicitly. A finite calibration supports only that test.
