# Agentic Lean 4 Formalizer

[简体中文](README.zh-CN.md) · [Agent instructions](SKILL.md) · [Configuration](docs/configuration.md) · [Audit case study](docs/audit-case-study.md)

`lake build` only proves that a proof matches its formal Lean type—not that the Lean type matches your mathematics. A green build can still hide a swapped quantifier, a weakened inequality, a vacuous domain, or a conclusion smuggled into a hypothesis structure.

Shaped by a 100+ card, 400+ module mathematical-physics formalization workflow, **Agentic Lean 4 Formalizer** binds Markdown blueprint cards to Lean 4 declarations, decouples fast single-card proof iteration from contract-pinned formal acceptance, and pairs zero-token mechanical checks with a fresh, read-only signature `Auditor`.

<p align="center">
  <img src="docs/assets/architecture.svg" alt="Role-separated Lean 4 formalization and independent read-only audit architecture" width="680"/>
</p>

## Battle-tested role routing & benchmarks

Multi-agent formalization succeeds or stalls on role assignment. Controlled multi-model trials across our mathematical-physics benchmark and synthetic Lean 4.36.0 proof suites point to a clear production stack:

- **Recommended default stack:** **`GPT-6.3 Astra (xhigh)`** (or `GPT-6.2 Astra (xhigh)`) as **Orchestrator** · **`GPT-6.2 Sol (xhigh)`** as **Drafter & Prover** · a fresh, strictly read-only **`GPT-6.3 Astra (xhigh / ultra)`** (or cross-family reasoner) session as **Auditor**.
- **Do not skimp on the Orchestrator.** Scoping assumptions, decomposing obligations, and diagnosing compiler feedback require a top-tier reasoner with reliable delivery discipline. On a 15-problem mathematical-physics and Lean repair benchmark under tight per-task caps (`240 s`, `1,600` chars), **`GPT-6.2 Astra (xhigh)`** and **`GPT-6.2 Sol (xhigh)`** both scored **15/15** strict passes with zero timeouts—with `Astra (xhigh)` clearing the hardest tier **34.7% faster** than `Sol` (`161.1 s` vs `246.7 s`). Under the same limits, **`Gemini 4 Neon (High)`** delivered only **4/15** (`8` timeouts, `3` over-length responses). In end-to-end `Orchestrator / Prover / Auditor` matrix runs, **`Astra / Sol / Astra` (`xhigh`)** was the only pairing to clear **2/2** full workflows with independent sign-off, cutting quota cost per accepted target by more than half versus an all-Astra stack.
- **`GPT-6.2 Sol (xhigh)` outperforms `Astra` as the primary Prover.** General reasoning strength does not automatically translate into one-shot Lean 4 elaboration success. On paired multi-step research targets (two independent first drafts each), **`GPT-6.2 Sol (xhigh)`** compiled **2/4** first drafts cleanly while **`GPT-6.2 Astra (xhigh)`** went **0/4**, repeatedly tripping over Lean projection typing and unqualified `simp` lemmas. Across 6 unseen proof-synthesis families (`240 s` cap), **`GPT-6.2 Sol (xhigh)`** solved **6/6** on the first attempt, ahead of **`GPT-6.3 Astra (xhigh)`** (**5/6**, with faster median latency `74.5 s` vs `118.7 s`) and **`GPT-6.2 Astra (xhigh)`** (**4/6**). Once given Lean compiler diagnostics, both `Sol` and `Astra` reached **5/5** on matched repairs (and `Astra` introduced fewer out-of-zone edits when logs were withheld). Put **`GPT-6.2 Sol (xhigh)`** on heavy proof construction—optionally letting `GPT-6.3 Astra (xhigh)` draft small, cleanly scoped lemmas—and keep `Astra` focused on orchestration and read-only auditing.
- **`DeepSeek Flash 1214` (`High` / `Max`) still trails `GPT-6.2 Sol (xhigh)` on Lean proving—and `Max` is not worth the extra spend.** We ran a head-to-head on Lean 4.36.0 (`Std` only, `210 s` limit per call) across 6 synthetic proof-filling tasks (at most 1 retry on rejection) plus 3 shared broken-proof repair tasks (1 attempt each, identical Lean diagnostics):

| Metric (Lean 4.36.0 + Std) | `GPT-6.2 Sol (xhigh)` | `DeepSeek Flash 1214 (High)` | `DeepSeek Flash 1214 (Max)` |
|---|---:|---:|---:|
| Proof gaps · 1st attempt (raw worker) | 3/6 | 2/6 | 3/6 |
| Proof gaps · ≤1 retry (raw worker) | **6/6** | 3/6 | 5/6 |
| Proof gaps · 1st attempt (block indent normalized) | **6/6** | 5/6 | 4/6 |
| Proof gaps · ≤1 retry (block indent normalized) | **6/6** | **6/6** | 5/6 |
| Shared repair tasks (raw worker → indent normalized) | 0/3 → **3/3** | **3/3** → **3/3** | 1/3 → 2/3 |
| 6 first drafts total latency (median) | **71.1 s** (10.9 s) | 138.3 s (**7.6 s**) | 94.4 s (8.1 s) |
| 6 tasks total latency incl. retries | **127.9 s** | 509.4 s | 200.9 s |

`DeepSeek Flash 1214 (High)` is snappy on short goals (`7.6 s` median first draft), but suffers severe long-tail latency spikes on harder inductive obligations (`509.4 s` with retries, including a `210 s` timeout) and still lags `Sol (xhigh)` on first-draft accuracy (`5/6` vs `6/6`). Pushing `Flash 1214` from `High` to `Max` across the 9 initial calls burned more time (`196.2 s` vs `173.4 s`) and **19% more output tokens** (`45,740` vs `38,420`) while *lowering* normalized accuracy (`4/6` first drafts, `2/3` shared repairs). Keep **`GPT-6.2 Sol (xhigh)`** as your primary Prover; if you use `DeepSeek Flash 1214` for fast budget prescreening, leave it on **`High`**.

> **Why report block-indent normalization?** CLI provers frequently indent an entire fenced tactic block uniformly. Earlier worker builds stripped whitespace from line 1 before `dedent`, turning valid proofs into Lean layout errors (dropping `Sol` repairs from `3/3` to `0/3`). `v0.2.0` normalizes common block indentation in `lean_worker.py` out of the box; reporting both numbers shows why separating harness formatting from proof validity is essential when routing models.

## Quickstart: check one card

Requires Python 3.11+ (standard library only) and Lake on `PATH` (or `FORMALIZER_LAKE`). All three bundled example projects target Lean `4.36.0` with zero external packages. Run in a disposable copy of the repository root since Lake writes build artifacts:

```sh
python scripts/check_cards.py --root examples/mini-blueprint --card triangular-bound
python scripts/verify.py --root examples/mini-blueprint --card triangular-bound --strict
```

The mini example proves an upper bound **conditional on** an explicit closed-form input supplied by the caller. Scoped `--card` checks validate that card's structure and outgoing links, build only its linked modules and their imports, verify declaration origins and transitive `#print axioms` against the whitelist, and (under `--strict`) reject any `sorry` build warnings—even while the library root or unrelated cards remain unfinished. **Remove `--card triangular-bound` from both commands for full-library integration.**

See [card-format.md](references/card-format.md) to structure your own blueprint, `scripts/card_brief.py --root examples/mini-blueprint --card triangular-bound` for zero-LLM card briefings and signature hints, and `scripts/coverage_audit.py --root examples/mini-blueprint --show-core` to prioritize work across dependency closures.

## Formal delivery & independent signature audit

Before drafting, freeze an author-approved [contract](examples/mini-blueprint/contract.json) specifying exact target types, allowed explicit inputs, and a clean downstream use expression (`$decl`), and record its SHA-256 digest independently. Follow the [delivery guide](references/verification.md) to run contract verification (which implies `--strict` and probes compiled artifacts in a clean import environment).

The Orchestrator owns scope and acceptance:

1. **Isolate the Auditor.** Send only the proof-stripped strict signature bundle (`audit_bundle.py --strict`) to a fresh, externally restricted read-only `Auditor` session.
2. **Enforce solver–reviewer separation.** Declare every solver and substantive editor via repeated `--contributor-model` flags (or bind to a measured `--run-id`). Overlapping auditor and solver models are rejected by default; `--allow-same-auditor` or undeclared contributors mark reports `degraded` or `unknown` (diagnostic only, never formal sign-off).
3. **Gate mathematical changes on human approval.** Read the verdict even on exit `0`. The Auditor outputs Fix Specs rather than code patches, and any finding with `changes_statement: true` is automatically normalized to `needs-human` per the [role protocol](references/role-protocol.md).

To configure a project, copy [formalizer.example.toml](formalizer.example.toml) to `formalizer.toml` and keep API keys outside version control. **Always compile generated Lean and untrusted dependencies inside a real container, sandbox, or VM**—Lean supports arbitrary compile-time execution.

## Keyless offline walkthrough & telemetry

All bundled examples include deterministic in-process mock responses so you can exercise the entire escalation and canary-audit pipeline offline without API keys (leave role base URLs and key variables unset, and write to fresh output paths):

```sh
python scripts/verify.py --root examples/mini-blueprint --strict
python -c "import shutil; shutil.copyfile('examples/mini-blueprint/lean/Blueprint/Practice.lean', 'Practice.lean')"
python scripts/lean_worker.py --root examples/mini-blueprint --file Practice.lean --write --n 1 --rounds 2 --export-stuck stuck.md
```

The worker solves the arithmetic subgoal via local prescreening, exits `1` on the remaining obligation, and exports a structured handoff (`stuck.md`). Escalate it to the `Prover` role and run a canary-calibrated `Auditor` check:

```sh
python scripts/run_role.py --root examples/mini-blueprint --role prover --input stuck.md --out prover.md
python scripts/verify.py --root examples/audit-demo --strict
python scripts/audit_bundle.py --root examples/mini-blueprint triangular-bound --strict --out audit_bundle.md --canary examples/audit-demo
python scripts/run_role.py --root examples/mini-blueprint --role auditor --input audit_bundle.md --out audit_report.md --canary-meta audit_bundle.canary.json --contributor-model mock-drafter
```

Explore `examples/audit-demo` and the [audit case study](docs/audit-case-study.md) for six subtle cards that pass `verify.py --strict` with zero `sorry` while Formalizing the Wrong Mathematics™ (vacuous structure, smuggled conclusion, quantifier swap, strictness drift, input scope drift, and dropped naturality).

For controlled benchmarks and cost accounting, pass a shared `--run-id` from the first command following the [collection procedure](references/collection.md) to record per-attempt token breakdowns (`prompt`, `cached`, `cache_write`, `completion`, `reasoning`), host-session transcript imports (`Antigravity`, `Claude Code`, `Codex`), wall-time interval unions, and versioned API-equivalent pricing (`prices.json`). Routine daily checks log lightweight step metadata to `.formalizer/ledger.jsonl` (disable anytime with `--no-ledger`).

[Configuration](docs/configuration.md) · [Delivery & repair checks](references/verification.md) · [Role protocol](references/role-protocol.md) · [Run collection](references/collection.md) · [Mathlib search](references/mathlib-search.md) · [License](LICENSE)
