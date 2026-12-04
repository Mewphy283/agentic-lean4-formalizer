# Configuration

Start with [formalizer.example.toml](../formalizer.example.toml); copy it as `formalizer.toml` into the blueprint root. See the working [mini configuration](../examples/mini-blueprint/formalizer.toml) and [audit configuration](../examples/audit-demo/formalizer.toml).

All workflow scripts accept `--config FILE` and `--root DIR` (except the standalone mock server). Without either, discovery walks from the working directory up to the nearest `formalizer.toml`. With `--root`, it checks only that root; with `--config`, the config parent is the default root unless explicitly overridden. Omitted settings inherit the example defaults; `params` tables replace rather than merge. Command-line input/output paths are relative to the invoking working directory, not automatically to the blueprint root.

## Paths and Lean

```toml
[paths]
cards = "cards"
math = "math"
targets = ["claims"]
lean = "lean"
lean_lib = "Blueprint"
literature = "Literature.md"

[lean]
lake = ""
module_system = false
allowed_axioms = ["propext", "Classical.choice", "Quot.sound"]
max_module_lines = 280
```

- `cards` and `lean` are relative to the blueprint root; `math` and `targets` are relative to the cards directory. `lean_lib` names both the library import and source subdirectory; `literature` is relative to the Lean directory.
- Lake discovery order: explicit `--lake` (where supported), process environment `FORMALIZER_LAKE`, `lean.lake`, PATH, then `~/.elan/bin/lake` (Unix/macOS) or `~/.elan/bin/lake.exe` (Windows). A configured executable can be root-relative or absolute. The worker also reads `FORMALIZER_LAKE` from its dotenv files. The other Lean commands use the process environment.
- Pin the Lean release in `lean/lean-toolchain`; manage Lean packages via the project's Lake configuration. `module_system = false` prompts the Drafter for ordinary imports; `true` prompts for `module`, `public import` and `@[expose] public section`. It does not migrate existing sources or change the Lean version.
- `allowed_axioms` is the whitelist checked against each linked declaration's transitive `#print axioms` output; `sorryAx` is rejected even if added. `verify.py --strict` also rejects build warnings about `sorry`. Keep external inputs explicit, not global axioms.
- `max_module_lines` bounds generated draft length (not all existing source files).

## Policy

```toml
[policy]
deferred = []
forbidden = [
  "sorry", "admit", "axiom", "#eval", "run_cmd", "IO.Process",
  "unsafe", "implemented_by", "extern", "initialize", "debug.skipKernelTC"
]
require_human_for_statement_change = true
```

`deferred` lists card IDs excluded from core partial work; the coverage tool also recognizes card frontmatter `formalize: deferred` and `--deferred-file` (one ID per line). Deferred work is still outstanding in the target closure.

`forbidden` is a lexical worker lint, ignoring comments, with `sorry` temporarily allowed in draft/incomplete skeletons. It is not a security sandbox: Lean supports compile-time execution. Isolate untrusted generated Lean in a real container/VM/sandbox, including elaboration and builds.

Keep `require_human_for_statement_change = true`. The role runner unconditionally normalizes any `changes_statement: true` finding to `needs-human`; this setting documents the human-gate policy, not a switch that disables normalization. The Orchestrator must obtain approval before changing mathematics.

## Roles

Each of `[roles.drafter]`, `[roles.prover]`, and `[roles.auditor]` supports `backend = "api"`, `"cli"`, or `"mock"`. For example:

```toml
[roles.drafter]
backend = "api"
model = "your-drafter"
base_url_env = "DRAFTER_BASE_URL"
api_key_env = "DRAFTER_API_KEY"
params = { stream = true }

[roles.prover]
backend = "cli"
argv = ["your-cli", "exec", "--model", "{model}", "-"]
models = ["your-prover-first", "your-prover-second"]
params = {}

[roles.auditor]
backend = "cli"
argv = ["your-cli", "exec", "--read-only", "--model", "{model}", "-"]
model = "your-distinct-auditor"
params = {}
```

The CLI executable and its flags here are placeholders, not commands for a particular provider.

### API

OpenAI-compatible chat-completions protocol via standard-library HTTP. Provide the base URL (e.g. an endpoint ending in `/v1`); the client appends `/chat/completions` unless already present. It supports nonstreaming JSON and SSE streaming. The configured key is sent as a Bearer token when nonempty. Use optional provider-supported `params`, such as `stream`, `temperature`, and `reasoning_effort` only where accepted; use `params = {}` to avoid incompatible inherited settings. Null options and incompatible nonstreaming `stream_options` are omitted; model and messages are controlled by the client. The worker passes `max_tokens` from its CLI (default 6144).

### CLI

`argv` must be an argument array for an installed CLI; no shell is used. Replace `{model}` with the selected identifier. The prompt is sent via stdin unless an argument contains `{prompt_file}`, in which case the client creates a temporary Markdown prompt file under the blueprint's `.formalizer/` directory and deletes it afterward. The backend returns stdout. Configure the Auditor with an actual read-only mode; the runner checks for an explicit read-only marker (e.g. `--read-only` or `=read-only` suffix), but cannot verify the CLI honors it. Enforce permissions externally.

### Mock

`backend = "mock"` uses deterministic in-process fixtures if its base URL is unset, otherwise the local HTTP-compatible fixture can be used. See the [quickstart](../README.md). No credentials are needed; use a clean local environment. Mock results do not validate semantic reasoning.

### Escalation and independence

`roles.prover.models` is an ordered escalation list; the role runner tries every configured identifier and gathers nonempty candidate responses (including a separately configured `model` if present and distinct). `run_role.py --model` selects one identifier for that invocation; the worker uses only its selected model, normally the first configured identifier. The runner rejects auditor identifiers matching configured Drafter or Prover identifiers. `--allow-same-auditor` permits overlap with `independence: degraded` in the report/ledger. Distinct identifiers are only an identifier-level check, not proof of cross-provider independence. Always keep the Auditor read-only and separate from code-writing sessions; never use it to patch.

## Credentials and environment

See [.env.example](../.env.example). Role environment names default to `DRAFTER_BASE_URL` / `DRAFTER_API_KEY`, `PROVER_BASE_URL` / `PROVER_API_KEY`, and `AUDITOR_BASE_URL` / `AUDITOR_API_KEY`. Set real values outside version control. Process environment takes precedence over dotenv values; for the worker an explicit `--env` file is read first, then root `.env.local`, then root `.env`. The role runner loads the two root dotenv files. Never put secrets in `argv`, prompts, cards, reports or committed config.

## Hooks

```toml
[hooks]
post_verify = []
```

Populate `post_verify` with arrays of argument strings, e.g. `[["python", "--version"]]`. Only `verify.py --hooks` runs them, after successful verification, with the blueprint root as working directory and no shell. Nonzero exit fails verification. Hooks are trusted host-side commands, not a code execution channel for generated content. Keep them disabled in untrusted work.

## Ledger

`.formalizer/ledger.jsonl` is written by the worker and role runner, one metadata record per line. `--no-ledger` disables logging for an invocation. `coverage_audit.py --ledger` aggregates the default ledger; `--ledger-path` chooses another file, `--since YYYY-MM-DD` filters by date, and `--json` outputs JSON. See the [schema](../references/role-protocol.md). The ledger is ignored by version control by default; review identifiers and metrics before publishing. Reports do not contain raw prompt/code/credential fields.
