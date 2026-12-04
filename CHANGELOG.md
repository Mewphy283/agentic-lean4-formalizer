# Changelog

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
