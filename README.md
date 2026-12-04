# Agentic Lean 4 Formalizer

[简体中文](README.zh-CN.md)

Lean's kernel will catch every broken proof, **but it will happily accept a broken formalization**. Ask an LLM to formalize a theorem and it may hand you a green `lake build` with zero `sorry`—while quietly swapping `∃ C, ∀ n` to `∀ n, ∃ C`, weakening `<` to `≤`, smuggling the conclusion into a `structure` field, or defining a vacuous input type.

**Agentic Lean 4 Formalizer** is a lightweight, model-agnostic workflow and Python stdlib toolchain for turning Markdown mathematical blueprint cards into Lean 4—and catching those silent translation bugs before they poison downstream results.

---

## Why use this?

Plenty of great Lean 4 agent skills already exist for proof search. This repo focuses on the surrounding workflow once a project grows past a handful of files:

1. **Blueprint cards with honest coverage.** Every math card declares whether it is `full`, `partial`, `input` (an explicit cited assumption, not a hidden axiom), or `setting` (definitions and setup). Dependency closure on target/claim cards tells you which upstream results still block a main theorem—and lets you defer lower-priority examples without losing track of them.
2. **Signature-only, independent faithfulness audits.** Every 3–5 cards, `audit_bundle.py` strips out all tactic proof bodies and packs only the math statements, Lean `structure`/`def` bodies, theorem signatures, and kernel-expanded `#check @...` types. A separate, strictly read-only **Auditor** checks whether the Lean code actually says what the math card says—tested with a hidden planted-bug **canary** so you know if the auditor is asleep at the wheel.
3. **Zero-LLM local plumbing (Python ≥ 3.11, zero `pip` deps).** Card briefings, one-line signature hints, local 0-token tactic prescreening (`rfl` / `simp` / `simp_all` / `omega`), `trace_state` goal capture, strict `verify.py` builds + transitive axiom whitelisting, and an optional escalation ledger (`ledger.jsonl`) all run locally with standard Python.

---

## How the roles fit together

<p align="center">
  <img src="docs/assets/architecture.svg" alt="Agentic Lean 4 Formalizer Role Architecture" width="680"/>
</p>

- **Orchestrator**: Whatever coding or research agent loads [SKILL.md](SKILL.md). Keeps context small, writes ≤50-line specs, and stays out of raw proof loops.
- **Drafter** & **Prover**: Can use any OpenAI-compatible API or CLI—and if API budget isn't a concern, you can merge them into one model.
- **Auditor (strictly read-only, never writes code)**: Diagnoses translation drift and writes short **Fix Specs**, which go back to the Prover to implement. If a Fix Spec would alter a card's `Assumptions` or `Statement`, `run_role.py` automatically marks it `needs-human` and pauses for the human author.
- **Enforced separation**: `run_role.py` refuses to run an Auditor that shares a model name with the Drafter or Prover. If you only have access to one model, pass `--allow-same-auditor`—it will run, and stamp `independence: degraded` on the report and ledger so you never lose track of it.

---

## 5-minute quickstart (after installing `elan`)

Requirements: **Python ≥ 3.11** and **[elan](https://github.com/leanprover/elan)** on `PATH` (or `FORMALIZER_LAKE` set). All three bundled examples are **pure Lean 4 (`v4.36.0`) with zero external packages**—no multi-GB Mathlib cache needed. *(Downloading Lean 4.36.0 for the very first time may take a couple of minutes.)*

### 1. Verify the bundled examples

From the repo root:

```sh
python scripts/verify.py --root examples/mini-blueprint --strict
python scripts/check_cards.py --root examples/mini-blueprint
python scripts/coverage_audit.py --root examples/mini-blueprint --show-core
python scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound
```

For a category-theory example with no Mathlib, try [`examples/yoneda-blueprint/`](examples/yoneda-blueprint/): it proves the Yoneda lemma (including both naturality laws) and the fully faithful Yoneda embedding.

```sh
python scripts/verify.py --root examples/yoneda-blueprint --strict
python scripts/check_cards.py --root examples/yoneda-blueprint
python scripts/coverage_audit.py --root examples/yoneda-blueprint --show-core
```

Now run the exact same strict checks on `examples/audit-demo`:

```sh
python scripts/verify.py --root examples/audit-demo --strict
python scripts/check_cards.py --root examples/audit-demo
python scripts/coverage_audit.py --root examples/audit-demo
```

All 6 cards in `audit-demo` compile cleanly with zero `sorry` and only standard axioms—yet every single one is mathematically unfaithful (vacuous structure, smuggled conclusion, swapped quantifiers, weakened bound, over-broad literature input, and dropped naturality). See the [audit case study](docs/audit-case-study.md) for the full breakdown.

### 2. Try the full worker + escalation + canary-audit loop (no API key needed)

Start the built-in local mock server in one terminal:

```sh
python scripts/mock_llm_server.py --port 8765
```

In your main terminal, point the three roles at it:

```sh
# Bash / Zsh
export DRAFTER_BASE_URL=http://127.0.0.1:8765/v1
export PROVER_BASE_URL=http://127.0.0.1:8765/v1
export AUDITOR_BASE_URL=http://127.0.0.1:8765/v1
```

```powershell
# PowerShell
$env:DRAFTER_BASE_URL = "http://127.0.0.1:8765/v1"
$env:PROVER_BASE_URL  = "http://127.0.0.1:8765/v1"
$env:AUDITOR_BASE_URL = "http://127.0.0.1:8765/v1"
```

Run the smoke test, then run `lean_worker.py` on a disposable copy of `Practice.lean` (it has two `sorry`s: one closed immediately by 0-token `omega`, one left stuck to exercise escalation):

```sh
python scripts/lean_worker.py --root examples/mini-blueprint --backend mock --smoke
python -c "import shutil; shutil.copyfile('examples/mini-blueprint/lean/Blueprint/Practice.lean', 'Practice.lean')"
python scripts/lean_worker.py --root examples/mini-blueprint --backend mock --mode fill --file Practice.lean --write --n 1 --rounds 2 --export-stuck stuck.md
```

The fill command intentionally exits `1` after solving the first goal and exporting `stuck.md`. Hand `stuck.md` to the Prover, then run a signature-only audit with a hidden canary mixed in from `examples/audit-demo`:

```sh
python scripts/run_role.py --root examples/mini-blueprint --role prover --input stuck.md --out prover.md

python scripts/audit_bundle.py --root examples/mini-blueprint triangular-numbers closed-form-input triangular-bound --out audit_bundle.md --canary examples/audit-demo
python scripts/run_role.py --root examples/mini-blueprint --role auditor --input audit_bundle.md --out audit_report.md --canary-meta audit_bundle.canary.json

python scripts/audit_bundle.py --root examples/audit-demo vacuous-structure smuggled-assumption quantifier-swap strictness-drift input-scope-drift missing-naturality --out demo_bundle.md
python scripts/run_role.py --root examples/audit-demo --role auditor --input demo_bundle.md --out demo_report.md
```

Check `audit_report.md` (canary caught) and `demo_report.md` (all 6 defects flagged, with statement-changing bugs gated as `needs-human`). When you're done, hit `Ctrl+C` on the mock server and delete the temporary files (`Practice.lean`, `stuck.md`, `prover.md`, `*_bundle.*`, `*_report.md`).

---

## Configuration & Security

Copy [formalizer.example.toml](formalizer.example.toml) to `formalizer.toml` at the root of your blueprint project and put API keys in environment variables (see [.env.example](.env.example)). Every role can independently use an OpenAI-compatible `api`, a `cli` command template (prompt sent over stdin), or `mock`. Full options—including `module_system` for Lean's `module`/`public import` syntax and opt-in `--hooks`—live in [docs/configuration.md](docs/configuration.md).

> [!WARNING]
> **Run untrusted Lean code in a real sandbox.** Lean can execute arbitrary code at compile time (`#eval`, `run_cmd`, `initialize`, `IO.Process`, etc.). `policy.forbidden` catches obvious patterns as a convenience, **not** as a security boundary. If you let an LLM generate Lean files automatically, run builds inside a container or VM.

---

## Tracking escalation with `ledger.jsonl`

Every run of `lean_worker.py` and `run_role.py` appends one small JSON metadata line to `.formalizer/ledger.jsonl` (roles, model names, pass/stuck/verdict outcomes, round counts, token totals, timing—never prompts, proofs, or keys; pass `--no-ledger` to disable). Aggregate it anytime with:

```sh
python scripts/coverage_audit.py --root examples/mini-blueprint --ledger --json
```

This lets you measure—instead of guessing—how much work your cheap Drafter clears on round 1, how often you escalate to the Prover, and what your Auditor's canary recall looks like.

---

## Our setup

We built this workflow while formalizing a private mathematical research blueprint and currently run four roles:

| Role | Model |
| :--- | :--- |
| Orchestrator | Gemini Neon |
| Drafter | MiniMax M4 |
| Prover | GPT-6.2 Sol |
| Read-Only Auditor | GPT-6.2 Astra |

Because our Prover and Auditor come from the same model family, they only give partial independence—so we rely on proof-stripped bundles, fresh read-only sessions, a fixed checklist, and canary checks. If you have a strong model from a different provider for the Auditor, even better.

As of December 2026, this setup has been tested on a private blueprint with **106 math cards, 434 Lean modules, and 1,958 linked declarations**, reaching **0 `CRITICAL`** findings after multiple rounds of signature-only auditing and patching.

---

## Docs & License

- **Agent manual**: [SKILL.md](SKILL.md) · [中文手册](SKILL.zh-CN.md)
- **Guides**: [Audit case study](docs/audit-case-study.md) ([中文](docs/audit-case-study.zh-CN.md)) · [Configuration](docs/configuration.md)
- **Specs**: [Card format](references/card-format.md) · [Role protocol](references/role-protocol.md) · [Mathlib search](references/mathlib-search.md)
- **License**: [MIT](LICENSE)
