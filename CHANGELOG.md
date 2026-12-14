# Changelog

## v0.2.0 (2026-12-14)

Major field-driven upgrade decoupling daily single-card proof iteration, contract-pinned formal acceptance, and per-attempt benchmark telemetry.

### Highlights
- **Scoped daily checks vs. full-library integration (scope change):** Separate routine proof work, formal delivery, and optional measurement in streamlined 44-line bilingual `SKILL.md` / `SKILL.zh-CN.md` entry points. `verify.py --card ID` and `check_cards.py --card ID` now check only the selected card, its outgoing links, and its compiled module closure (plus configurable `lean.verify_timeout` and prose `.lean` link handling); omit `--card` for full-library integration.
- **Contract-pinned verification & strict signature bundles:** Pre-draft `contract.json` SHA-256 pinning (`--contract`, `--contract-sha256`, `--contract-report`) verifies exact compiled declaration types, clean downstream `$decl` usage probes, and compiled import-graph fingerprints. `audit_bundle.py --strict` resolves structure projections, scoped instances, and inline attribute/section prefixes, includes complete relevant definitions by default, and blocks truncated evidence.
- **Review-time independence & audit controls:** Check Auditor separation against declared `--contributor-model` entries and recorded `--run-id` solver identities (`unknown` without contributor evidence; diagnostic-only alongside `degraded`). Require create-only verdict files, support `--audit-workdir` external directory execution and `--regression` follow-up labeling, and add `expected_any` phrase matching for canary scoring.
- **Worker block-indent normalization, check caching & repair attribution:** Normalize uniform block indentation across fenced, unfenced, and `by`-prefixed tactic responses in `lean_worker.py`; reuse identical candidate checks within a single invocation and short-circuit lexical policy failures before invoking Lean; pair retries with the submitted fragment and diagnostics under `--max-calls`, `--max-sources`, and `--time-budget` (`--evidence-dir`); and add `scripts/check_repair.py` for visible symbol disambiguation and isolated syntactic-block cross-replay.
- **Scoped run observations & cost accounting:** Support isolated run ledgers (`--run-id`), five-way token breakdowns (`prompt`, `cached`, `cache_write`, `completion`, `reasoning`) with automatic `reasoning_effort` extraction, idempotent host-session transcript imports (`Antigravity`, `Claude Code`, `Codex`), Lean subprocess metrics, per-card rollups (`coverage_audit.py --by-card`), and separate versioned API-equivalent pricing (`--prices`).
- **Battle-tested role routing & multi-model benchmarks:** Document controlled multi-model results and production role recommendations (`Orchestrator`, `Drafter/Prover`, `Auditor`) in bilingual `README.md` / `README.zh-CN.md`.

## v0.1.0 (2026-12-04)

Initial public release of **Agentic Lean 4 Formalizer**.

### Highlights
- **Role-separated workflow (Option A):** Orchestrator, Drafter, Prover (ordered escalation list), and a strictly read-only, fresh-session Auditor. Model-identifier overlap between Auditor and write/prove roles is rejected by default (`--allow-same-auditor` opts in and marks reports and ledger entries `independence: degraded`). Statement-changing Fix Specs are automatically gated as `needs-human`.
- **Zero-dependency Python toolchain (`scripts/`):** Python ≥ 3.11 standard library only (`tomllib`, `urllib.request`, `http.server`). Covers coverage & dependency-closure auditing (`coverage_audit.py`), zero-LLM card briefings & signature hints (`card_brief.py`), autonomous skeleton drafting & per-`sorry` filling (`lean_worker.py`), proof-stripped signature audit bundles with `#check @...` expanded types & planted-bug canary injection (`audit_bundle.py`), role runner (`run_role.py`), strict Lean build + transitive axiom whitelist verifier (`verify.py`), card structure checker (`check_cards.py`), and a keyless local mock server (`mock_llm_server.py`).
- **Metadata-only escalation ledger (`.formalizer/ledger.jsonl`):** Tracks role attribution, escalation rates, round-1 pass rates, token share, and canary recall without logging prompts, proofs, or keys (`coverage_audit.py --ledger`).
- **Three pure Lean 4 (`v4.36.0`) examples with zero external packages:**
  - `examples/mini-blueprint/` — conditional triangular-number bound (`setting` + `input` + `theorem` + `claim`) plus `Practice.lean` for keyless prescreen/escalation testing.
  - `examples/yoneda-blueprint/` — self-contained Yoneda lemma (both naturality laws) and fully faithful Yoneda embedding (`15` verified declarations, zero Mathlib).
  - `examples/audit-demo/` — 6 cards that compile cleanly and pass `verify.py --strict` while hiding classic faithfulness defects (vacuous structure, smuggled conclusion, quantifier swap, strictness drift, over-broad literature input, and dropped naturality).
- **Bilingual documentation & 3-platform CI:** English and Simplified Chinese `README`, `SKILL`, vertical SVG architecture diagrams, and audit case studies; verified on Ubuntu, macOS, and Windows via GitHub Actions.
