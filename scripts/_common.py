"""Shared configuration, source inspection, backend and metadata tools."""
from __future__ import annotations
import argparse
import copy
from contextlib import contextmanager
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
if __package__:
    from ._observations import cli_call, measured_call, counts
else:
    from _observations import cli_call, measured_call, counts

DEFAULTS = tomllib.loads((Path(__file__).resolve().parent.parent /
                          "formalizer.example.toml").read_text(encoding="utf-8-sig"))
LINK_RE = re.compile(r'\[([^\]\n]*)\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+"[^"]*")?\s*\)')
NAME = r"[\w'][\w'.]*"
PREFIX_MOD = r"(?:(?:@\[[^\]]+\]|(?:include|omit|set_option)\b[^\n]*?\bin)\s+)*"
DECL_RE = re.compile(rf"^\s*{PREFIX_MOD}(?:(?:public|private|protected|noncomputable|nonrec|unsafe|scoped|local)\s+)*(theorem|lemma|def|abbrev|structure|class|inductive|instance)\s+({NAME})")
COVERAGE = {"full", "partial", "input", "setting"}

def utf8_stdout():
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")

def run_identifier(value):
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", value)
            or re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", value)):
        raise ValueError("invalid run ID (use letters, digits, '_' or '-')")
    return value

def add_config_args(parser, *, runs=False):
    parser.add_argument("--config", type=Path)
    parser.add_argument("--root", type=Path)
    if runs:
        parser.add_argument("--run-id", type=run_identifier,
                            help="use a dedicated .formalizer/runs/ID/ledger.jsonl for observations")

def _merge(dst, src):
    for key, value in src.items():
        if key not in ("params", "headers") and isinstance(value, dict) and isinstance(dst.get(key), dict):
            _merge(dst[key], value)
        else:
            dst[key] = copy.deepcopy(value)

def _namespace(value):
    if isinstance(value, dict):
        return SimpleNamespace(**{k: (v if k in ("params", "headers") else _namespace(v))
                                  for k, v in value.items()})
    return value

def load_config(config_path: Path | None = None, root_override: Path | None = None, run_id=None):
    start = Path(root_override or Path.cwd()).resolve()
    if config_path is not None:
        config_path = Path(config_path).resolve()
        if not config_path.is_file():
            raise FileNotFoundError(config_path)
    else:
        candidates = [start] if root_override else [start, *start.parents]
        config_path = next((p / "formalizer.toml" for p in candidates
                            if (p / "formalizer.toml").is_file()), None)
    root = Path(root_override).resolve() if root_override else (config_path.parent if config_path else start)
    data = copy.deepcopy(DEFAULTS)
    if config_path:
        _merge(data, tomllib.loads(config_path.read_text(encoding="utf-8-sig")))
    cfg = _namespace(data)
    cfg.root_dir = root
    cfg.cards_dir = (root / cfg.paths.cards).resolve()
    cfg.math_dir = (cfg.cards_dir / cfg.paths.math).resolve()
    cfg.target_dirs = [(cfg.cards_dir / p).resolve() for p in cfg.paths.targets]
    cfg.ledger_path = root / ".formalizer" / "ledger.jsonl"
    cfg.run_id = run_id
    if run_id is not None:
        cfg.ledger_path = root / ".formalizer" / "runs" / run_identifier(run_id) / "ledger.jsonl"
    cfg.config_path = config_path
    set_lean_dir(cfg, root / cfg.paths.lean)
    return cfg

def set_lean_dir(cfg, lean_dir):
    cfg.lean_dir = Path(lean_dir).resolve()
    cfg.lean_lib = cfg.paths.lean_lib
    cfg.lean_lib_dir = (cfg.lean_dir / cfg.lean_lib).resolve()
    cfg.literature_path = (cfg.lean_dir / cfg.paths.literature).resolve()

def read_text(path):
    return Path(path).read_text(encoding="utf-8-sig")

def markdown_links(text):
    for m in LINK_RE.finditer(text):
        yield m[1], m[2] or m[3]
    # Reference definitions also carry internal link targets.
    for m in re.finditer(r"(?m)^ {0,3}\[([^\]\n]+)\]:[ \t]*(?:<([^>]+)>|([^\s]+))", text):
        yield m[1], m[2] or m[3]

def local_link(raw, parent):
    if raw.startswith(("#", "//")):
        return None
    url = urlsplit(raw)
    if url.scheme or url.netloc or not url.path:
        return None
    return (parent / unquote(url.path)).resolve()

def extract_lean_links(text, card_path, cfg):
    found = []
    for name, raw in markdown_links(text):
        path = local_link(raw, Path(card_path).parent)
        name = name.strip(chr(96)+" ")
        if (path and path.suffix == ".lean" and path.is_relative_to(cfg.lean_lib_dir)
                and not name.endswith(".lean") and re.fullmatch(NAME, name)):
            found.append((name, path.relative_to(cfg.lean_dir).as_posix()))
    return list(dict.fromkeys(found))

def parse_frontmatter(text):
    """Parse the supported frontmatter subset: scalar fields and simple lists."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing frontmatter")
    try:
        stop = lines.index("---", 1)
    except ValueError:
        raise ValueError("unterminated frontmatter") from None
    fields = {}
    last_key = None
    for line in lines[1:stop]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.fullmatch(r"\s+-\s+(.+)", line)
        if item and last_key is not None and fields[last_key] == "":
            fields[last_key] = []
        if item and last_key is not None and isinstance(fields[last_key], list):
            fields[last_key].append(item[1])
            continue
        m = re.fullmatch(r"([\w-]+):\s*(.*)", line)
        if not m or m[1] in fields:
            raise ValueError("invalid or duplicate frontmatter field")
        value = m[2].strip()
        if value.startswith(('"', "'")):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError("unterminated quoted frontmatter value")
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0]
        if value.startswith(("[", "{")) and not value.endswith("]" if value[0] == "[" else "}"):
            raise ValueError("unterminated frontmatter flow value")
        fields[m[1]] = value
        last_key = m[1]
    return fields

def parse_card(path, cfg):
    path = Path(path).resolve()
    text = read_text(path)
    try:
        fields = parse_frontmatter(text)
    except ValueError:
        fields = {}
    def section(name):
        m = re.search(rf"^##[ \t]+{re.escape(name)}[ \t]*\n(.*?)(?=^##[ \t]|\Z)", text, re.M | re.S)
        return m[1].strip() if m else ""
    title = re.search(r"^#\s+(.+)$", text, re.M)
    lean = section("Lean")
    cov = re.search(r"^Coverage:\s*(full|partial|input|setting)\.", lean, re.M)
    links, math_deps = [], []
    for _, raw in markdown_links(text):
        dest = local_link(raw, path.parent)
        if dest and dest != path and dest.suffix.lower() == ".md":
            if dest.is_relative_to(cfg.cards_dir):
                links.append(dest.stem)
            if dest.is_relative_to(cfg.math_dir):
                math_deps.append(dest.stem)
    def scalar(key):
        value=fields.get(key,"")
        return value if isinstance(value,str) else ""
    statement = section("Statement")
    if not statement and scalar("kind") in {"setting", "definition"}:
        statement = section("Construction") or section("Definition")
    return dict(id=path.stem, cat=path.parent.name, title=title[1].strip() if title else path.stem,
                kind=scalar("kind"), status=scalar("status"),
                formalize=scalar("formalize"), coverage=cov[1] if cov else "open",
                assumptions=section("Assumptions"), statement=statement,
                proof=section("Proof"), lean=lean, decls=extract_lean_links(lean, path, cfg),
                links=list(dict.fromkeys(links)), math_deps=list(dict.fromkeys(math_deps)))

def card_files(directory, card=None):
    paths = sorted(Path(directory).rglob("*.md"))
    if card is None:
        return paths
    matches = [p for p in paths if p.stem.casefold() == card.casefold()]
    if len(matches) != 1 or matches[0].stem != card:
        raise ValueError(f"expected one math card with ID {card!r}")
    return matches

def resolve_card(cfg, card):
    candidate = Path(card)
    if candidate.is_file():
        return candidate.resolve()
    return card_files(cfg.math_dir, card)[0]

def literature_blocks(card_id, cfg):
    if not cfg.literature_path.is_file():
        return []
    return [block.strip() for block in re.split(r"(?m)^(?=## )", read_text(cfg.literature_path))
            if re.search(rf"(?<![\w-]){re.escape(card_id)}(?![\w-])", block)]

def find_lake(cfg, cli_lake=None):
    for value in (cli_lake, os.environ.get("FORMALIZER_LAKE"), cfg.lean.lake):
        if value:
            p = Path(value).expanduser()
            if not p.is_absolute() and (cfg.root_dir / p).is_file():
                p = cfg.root_dir / p
            found = shutil.which(str(p))
            return Path(found).resolve() if found else p
    found = shutil.which("lake")
    if found:
        return Path(found).resolve()
    p = Path.home() / ".elan" / "bin" / ("lake.exe" if os.name == "nt" else "lake")
    return p if p.is_file() else None

def read_lean_toolchain(lean_dir):
    p = Path(lean_dir) / "lean-toolchain"
    if p.is_file():
        m = re.search(r"v?(4(?:\.\d+){0,2}(?:-[\w.]+)?)", read_text(p).strip().split(":")[-1])
        if m:
            return m[1]
    return "4"

def strip_lean_comments(code, *, mask_strings=False):
    """Preserve positions. Policy lint can also mask plain string literals."""
    out = list(code)
    i, depth, quoted = 0, 0, False
    while i < len(code):
        pair = code[i:i+2]
        if depth:
            if pair == "/-":
                depth += 1
            elif pair == "-/":
                depth -= 1
            else:
                if code[i] != "\n":
                    out[i] = " "
                i += 1
                continue
            out[i:i+2] = "  "
            i += 2
        elif quoted:
            if code[i] == "\\":
                i += 2
                continue
            if code[i] == '"':
                quoted = False
                if mask_strings and (start == 0 or code[start-1] != "!"):
                    literal = code[start+1:i]
                    if "{" not in literal and "}" not in literal and "\n" not in literal:
                        out[start+1:i] = " " * len(literal)
            i += 1
        elif pair == "--":
            end = code.find("\n", i)
            if end == -1:
                end = len(code)
            out[i:end] = " " * (end-i)
            i = end
        elif pair == "/-":
            depth = 1
            out[i:i+2] = "  "
            i += 2
        else:
            if code[i] == '"':
                start = i
                quoted = True
            i += 1
    return "".join(out)

def source_declarations(lean_file):
    """Heuristic declaration blocks with qualified names and boundaries."""
    lines = strip_lean_comments(read_text(lean_file)).splitlines()
    stack, starts = [], []
    boundary = re.compile(r"^(?:namespace|section|end|variable|universe|open|(?:local |scoped )?notation|import|public import|set_option|attribute|example|#\w+)\b")
    for i, line in enumerate(lines):
        s = line.strip()
        m = DECL_RE.match(line)
        if m or boundary.match(line):
            if starts and starts[-1]["end"] is None:
                starts[-1]["end"] = i
        if match := re.match(r"namespace\s+("+NAME+r")", s):
            stack.append(("namespace", match[1]))
        elif match := re.match(r"(?:@\[[^\]]+\]\s*)*(?:public )?section(?:\s+("+NAME+r"))?", s):
            stack.append(("section", match[1]))
        elif re.match(r"end(?:\s|$)", s) and stack:
            stack.pop()
        elif m:
            prefix = [name for kind, name in stack if kind == "namespace"]
            name = m[2]
            full = name.removeprefix("_root_.") if name.startswith("_root_.") else ".".join(prefix+[name])
            starts.append(dict(kind=m[1], name=name, full_name=full, start=i, end=None,
                               private=bool(re.search(r"\bprivate\b", line[:m.start(1)]))))
    for decl in starts:
        if decl["end"] is None:
            decl["end"] = len(lines)
        block = "\n".join(lines[decl["start"]:decl["end"]]).strip()
        depth, split = 0, len(block)
        for match in re.finditer(r"\(|\)|\[|\]|\{|\}|:=|\bwhere\b", block):
            tok = match[0]
            if tok in ("(", "[", "{"):
                depth += 1
            elif tok in (")", "]", "}"):
                depth = max(0, depth-1)
            elif depth == 0:
                split = match.start()
                break
        decl["text"] = block
        decl["signature"] = " ".join(block[:split].split())
    return starts

def extract_source_signatures(lean_file, wanted_names=None, max_decls=65):
    if not Path(lean_file).is_file():
        return []
    results = []
    for d in source_declarations(lean_file):
        if d["private"] or (wanted_names is not None and not ({d["name"], d["full_name"]} & set(wanted_names))):
            continue
        sig = re.sub(r"\b"+re.escape(d["name"])+r"(?=\s|:|\(|$)",
                     lambda _: d["full_name"], d["signature"], count=1)
        if d["kind"] in ("class", "structure"):
            fields = re.findall(r"(?m)^\s+([\w']+)\s*:", d["text"])
            if fields:
                sig += " -- fields: " + ", ".join(fields)
        results.append(sig)
    return results[:max_decls]

def search_mathlib_signatures(queries, lean_dir, limit_per_query=8):
    root = Path(lean_dir) / ".lake/packages/mathlib/Mathlib"
    if not root.is_dir():
        return []
    results = []
    for query in queries:
        if not query.strip():
            continue
        if shutil.which("rg"):
            try:
                p = subprocess.run(["rg", "-l", "-F", "--glob", "*.lean", "--", query, "."],
                                   cwd=root, capture_output=True, encoding="utf-8", errors="replace", timeout=30)
                files = sorted(root / line for line in p.stdout.splitlines())
            except (OSError, subprocess.TimeoutExpired):
                files = sorted(root.rglob("*.lean"))
        else:
            files = sorted(root.rglob("*.lean"))
        hits = []
        for file in files:
            if not file.is_file() or query not in read_text(file):
                continue
            for sig in extract_source_signatures(file, max_decls=100000):
                if query in sig:
                    mod = "Mathlib." + ".".join(file.relative_to(root).with_suffix("").parts)
                    hits.append(f"-- [{mod}] {sig}")
                    if len(hits) >= limit_per_query:
                        break
            if len(hits) >= limit_per_query:
                break
        results.extend(hits)
    return results

def load_env_vars(root_dir, env_path=None):
    env = dict(os.environ)
    paths = ([Path(env_path)] if env_path else []) + [Path(root_dir)/".env.local", Path(root_dir)/".env"]
    for path in paths:
        if not path.is_file():
            continue
        for line in read_text(path).splitlines():
            m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
            if m:
                value = m[2].strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                    value = value[1:-1]
                env.setdefault(m[1], value)
    return env

class IndependenceError(ValueError):
    pass

def role_models(role):
    return list(dict.fromkeys([*getattr(role, "models", []),
                               *([role.model] if getattr(role, "model", None) else [])]))

_EFFORT_LEVEL = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_EFFORT_VALUE = re.compile(rf"""(["']?)({_EFFORT_LEVEL})\1""")

def cli_effort_argv(argv, requested=None):
    """Resolve a single explicit CLI effort slot without mutating the role template."""
    if not isinstance(argv, (tuple, list)) or not argv or not all(isinstance(arg, str) for arg in argv):
        raise ValueError("CLI argv must be a nonempty argument array")
    if requested is not None and (not isinstance(requested, str) or not re.fullmatch(_EFFORT_LEVEL, requested)):
        raise ValueError("CLI effort must be a single level identifier")
    command = list(argv)
    effort = None
    for i in range(1, len(argv)):
        if argv[i] == "--":
            break
        flag, equals, _ = argv[i].partition("=")
        if flag not in ("--effort", "--reasoning-effort", "-c", "--config"):
            continue
        index = i if equals else i + 1
        start = len(flag) + 1 if equals else 0
        value = argv[index][start:] if index < len(argv) else ""
        if flag in ("-c", "--config"):
            key = re.match(r"\s*(?:model_)?reasoning_effort\s*=\s*", value)
            if not key:
                continue
            start += key.end()
            value = value[key.end():].rstrip()
        match = _EFFORT_VALUE.fullmatch(value)
        if not match:
            raise ValueError("missing or invalid CLI effort value in argv")
        if effort is not None:
            raise ValueError("multiple CLI effort settings in argv")
        effort = match[2] if requested is None else requested
        if requested is not None:
            left, right = match.span(2)
            command[index] = argv[index][:start + left] + requested + argv[index][start + right:]
    if requested is not None and effort is None:
        raise ValueError("--effort requires an existing supported effort setting in CLI argv")
    return command, effort

def role_reasoning_effort(role, *, backend=None, requested=None):
    """Validate CLI overrides before dispatch and report only the effort sent in argv."""
    if (backend or getattr(role, "backend", None)) == "cli":
        return cli_effort_argv(getattr(role, "argv", []), requested)[1]
    if requested is not None:
        return requested
    direct = getattr(role, "reasoning_effort", None)
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    params = getattr(role, "params", None)
    if isinstance(params, dict):
        for key in ("reasoning_effort", "effort"):
            value = params.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    argv = getattr(role, "argv", None)
    if isinstance(argv, (list, tuple)):
        items = [str(arg) for arg in argv]
        for idx, arg in enumerate(items):
            m = re.search(r'(?:^|[\s,])(?:model_)?reasoning_effort\s*=\s*["\']?([^"\'\s,]+)["\']?', arg)
            if m:
                return m[1]
            m = re.fullmatch(r'--(?:reasoning-effort|effort)=["\']?([^"\'\s]+)["\']?', arg)
            if m:
                return m[1]
            if arg in ("--reasoning-effort", "--effort") and idx + 1 < len(items):
                value = items[idx + 1].strip().strip("\"'")
                if value:
                    return value
    return None

def check_auditor_independence(cfg, allow_same=False, contributors=(), auditor_ids=()):
    sources = set(role_models(cfg.roles.drafter) + role_models(cfg.roles.prover)) | set(contributors)
    auditors = set(auditor_ids) or set(role_models(cfg.roles.auditor))
    if sources & auditors or None in sources:
        if not allow_same:
            raise IndependenceError("auditor model overlaps with a drafting or proving model or contributor identity is unknown")
        return "degraded"
    return "independent"

def call_role_backend(cfg, role, prompt, *, backend=None, model=None, env=None, params=None, timeout=180,
                      observation=None):
    """Return (response text, usage dictionary); never echo credentials."""
    selected = getattr(cfg.roles, role)
    backend = backend or selected.backend
    models = role_models(selected)
    model = model or (models[0] if models else "")
    if getattr(cfg, "run_id", None):
        effort = role_reasoning_effort(selected, backend=backend,
                                       requested=(params or {}).get("reasoning_effort"))
        def dispatch(row):
            return _dispatch(cfg, selected, prompt, backend, model, env, params, timeout, row)
        return measured_call(cfg, role, backend, model, effort, observation, dispatch)
    return _dispatch(cfg, selected, prompt, backend, model, env, params, timeout, None)

def _dispatch(cfg, selected, prompt, backend, model, env, params, timeout, row):
    env = load_env_vars(cfg.root_dir) if env is None else env
    options = dict(selected.params)
    options.update(params or {})
    base_url = env.get(getattr(selected, "base_url_env", ""), "")
    if backend == "mock" and not base_url:
        if __package__:
            from .mock_llm_server import mock_response, usage_for
        else:
            from mock_llm_server import mock_response, usage_for
        response = mock_response(prompt)
        return response, usage_for(prompt, response)
    if backend in ("mock", "api"):
        if not base_url:
            raise ValueError("API base URL is not configured")
        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        stream = bool(options.get("stream", False))
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": stream}
        for k, v in options.items():
            if v is not None and k not in ("model", "messages", "stream") and (k != "stream_options" or (stream and v)):
                body[k] = v
        headers = {"Content-Type": "application/json", "User-Agent": "agentic-lean4-formalizer/0.1"}
        extra_headers = getattr(selected, "headers", None)
        if isinstance(extra_headers, dict):
            for hk, hv in extra_headers.items():
                if isinstance(hk, str) and isinstance(hv, str) and hk.lower() != "authorization":
                    headers[hk] = hv
        key = env.get(getattr(selected, "api_key_env", ""), "")
        if key:
            headers["Authorization"] = "Bearer " + key
        request = urllib.request.Request(endpoint, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if not stream:
                data = json.load(response)
                if row is not None:
                    row.update(server_model=data.get("model"), server_effort=data.get("reasoning_effort"),
                               _usage=data.get("usage"))
                return data["choices"][0]["message"].get("content") or "", data.get("usage") or {}
            chunks, usage = [], {}
            for line in response:
                line = line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    break
                data = json.loads(raw)
                if row is not None:
                    for attr, field in (("server_model", "model"), ("server_effort", "reasoning_effort")):
                        if data.get(field):
                            row[attr] = data[field]
                if data.get("usage"):
                    usage = data["usage"]
                    if row is not None:
                        row["_usage"] = usage
                for choice in data.get("choices", []):
                    chunks.append(choice.get("delta", {}).get("content") or "")
            return "".join(chunks), usage
    if backend == "cli":
        argv, _ = cli_effort_argv(getattr(selected, "argv", []), (params or {}).get("reasoning_effort"))
        cwd = getattr(cfg, "audit_workdir", cfg.root_dir) if selected is cfg.roles.auditor else cfg.root_dir
        prompt_file = None
        try:
            if any("{prompt_file}" in arg for arg in argv):
                directory = cwd / ".formalizer"
                directory.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                                 delete=False, suffix=".md") as f:
                    f.write(prompt)
                    prompt_file = Path(f.name)
            command = [arg.replace("{model}", model).replace("{prompt_file}", str(prompt_file or ""))
                       for arg in argv]
            options = dict(input=None if prompt_file else prompt, shell=False, cwd=cwd,
                           env=env, encoding="utf-8", errors="replace", capture_output=True, timeout=timeout)
            return cli_call(command, options, model, row)
        finally:
            if prompt_file:
                prompt_file.unlink(missing_ok=True)
    raise ValueError("unknown backend")

def describe_backend_error(exc):
    """Format backend errors with HTTP status and scrubbed body snippet, never credentials."""
    if isinstance(exc, urllib.error.HTTPError):
        snippet = ""
        try:
            raw = exc.read()
            if raw:
                snippet = " ".join(raw.decode("utf-8", errors="replace").split())[:200]
                snippet = re.sub(r"(?i)bearer\s+\S+", "Bearer <redacted>", snippet)
        except Exception:
            snippet = ""
        detail = f"HTTP {exc.code}" + (f" {exc.reason}" if exc.reason else "")
        return f"{detail}: {snippet}" if snippet else detail
    return type(exc).__name__

TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "cached_tokens", "reasoning_tokens")
TRANSCRIPT_FORMATS = ("auto", "antigravity", "claude-code", "codex")
_EFFORT_SUFFIX_RE = re.compile(r"^(?P<base>.+)-(?P<effort>low|medium|high|xhigh|max|ultra)$")

def _nonneg_int(value):
    return value if type(value) is int and value > 0 else 0

def _parse_iso_utc(value):
    text = str(value).strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def split_model_effort(raw_model):
    raw = str(raw_model or "").strip()
    if not raw:
        return None, None
    match = _EFFORT_SUFFIX_RE.match(raw)
    if match:
        return match.group("base"), match.group("effort")
    return raw, None

def detect_transcript_format(rows):
    for obj in rows:
        kind = obj.get("type")
        if kind == "PLANNER_RESPONSE":
            return "antigravity"
        if kind == "assistant" and isinstance(obj.get("message"), dict) and isinstance(obj["message"].get("usage"), dict):
            return "claude-code"
        payload = obj.get("payload")
        if (kind in ("turn_context", "token_usage_record", "turn.completed") or
                (kind == "event_msg" and isinstance(payload, dict) and payload.get("type") == "token_count")):
            return "codex"
    raise ValueError("could not detect transcript format; pass --transcript-format explicitly")

def parse_transcript_usage(path, *, fmt="auto", since=None, until=None,
                           inclusive_since=False, max_step_gap=20.0):
    """Extract normalized token usage grouped by (model, reasoning_effort) from a JSONL transcript."""
    if fmt not in TRANSCRIPT_FORMATS:
        raise ValueError(f"unsupported transcript format: {fmt}")
    if max_step_gap < 0:
        raise ValueError("max_step_gap must be nonnegative")
    since_dt = _parse_iso_utc(since) if since else None
    until_dt = _parse_iso_utc(until) if until else None
    rows = []
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    detected = detect_transcript_format(rows) if fmt == "auto" else fmt

    def in_window(dt):
        if since_dt is not None:
            if dt is None or (dt < since_dt if inclusive_since else dt <= since_dt):
                return False
        if until_dt is not None and (dt is None or dt > until_dt):
            return False
        return True

    def parse_ts(value):
        if not value:
            return None
        try:
            return _parse_iso_utc(value)
        except ValueError:
            return None

    events = []
    if detected == "antigravity":
        for obj in rows:
            if obj.get("type") != "PLANNER_RESPONSE":
                continue
            dt = parse_ts(obj.get("created_at"))
            if not in_window(dt):
                continue
            model, effort = split_model_effort(obj.get("model"))
            inp = _nonneg_int(obj.get("input_tokens"))
            cached = _nonneg_int(obj.get("cache_read_tokens"))
            out = _nonneg_int(obj.get("output_tokens"))
            reas = _nonneg_int(obj.get("reasoning_tokens"))
            events.append((dt, model, effort, inp + cached, cached, out, reas))
    elif detected == "claude-code":
        deduped = {}
        order = []
        for idx, obj in enumerate(rows):
            if obj.get("type") != "assistant":
                continue
            msg = obj.get("message")
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if not isinstance(usage, dict):
                continue
            dt = parse_ts(obj.get("timestamp"))
            if not in_window(dt):
                continue
            model, effort = split_model_effort(msg.get("model"))
            inp = _nonneg_int(usage.get("input_tokens"))
            cached = _nonneg_int(usage.get("cache_read_input_tokens"))
            created = _nonneg_int(usage.get("cache_creation_input_tokens"))
            out = _nonneg_int(usage.get("output_tokens"))
            reas = _nonneg_int(usage.get("reasoning_tokens"))
            rec = (dt, model, effort, inp + cached + created, cached, out, reas)
            msg_id = msg.get("id")
            key = ("id", msg_id) if isinstance(msg_id, str) and msg_id else ("idx", idx)
            if key not in deduped:
                order.append(key)
                deduped[key] = rec
            elif rec[5] >= deduped[key][5]:
                deduped[key] = rec
        events = [deduped[k] for k in order]
    elif detected == "codex":
        active_model, active_effort = None, None
        prev_total = None
        for obj in rows:
            kind = obj.get("type")
            payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else None
            if kind == "turn_context" and payload:
                m, e = split_model_effort(payload.get("model"))
                if m:
                    active_model = m
                if isinstance(payload.get("effort"), str) and payload["effort"].strip():
                    active_effort = payload["effort"].strip()
                elif e:
                    active_effort = e
                continue
            usage = None
            if kind == "event_msg" and payload and payload.get("type") == "token_count":
                info = payload.get("info") if isinstance(payload.get("info"), dict) else None
                last = info.get("last_token_usage") if info else None
                total = info.get("total_token_usage") if info else None
                if isinstance(last, dict):
                    sig = tuple(total.get(k) for k in ("input_tokens", "output_tokens", "total_tokens")) if isinstance(total, dict) else None
                    if sig is not None and sig == prev_total:
                        continue
                    prev_total = sig
                    usage = last
            elif kind == "turn.completed" and isinstance(obj.get("usage"), dict):
                usage = obj["usage"]
            if usage is None:
                continue
            dt = parse_ts(obj.get("timestamp"))
            if not in_window(dt):
                continue
            prompt = _nonneg_int(usage.get("input_tokens"))
            cached = _nonneg_int(usage.get("cached_input_tokens")) or _nonneg_int(usage.get("cached_tokens"))
            out = _nonneg_int(usage.get("output_tokens"))
            reas = _nonneg_int(usage.get("reasoning_output_tokens")) or _nonneg_int(usage.get("reasoning_tokens"))
            events.append((dt, active_model, active_effort, prompt, cached, out, reas))

    buckets = {}
    for dt, model, effort, prompt, cached, out, reas in events:
        key = (model, effort)
        if key not in buckets:
            buckets[key] = dict(model=model, reasoning_effort=effort, rounds=0, tokens=0,
                                prompt_tokens=0, completion_tokens=0, cached_tokens=0,
                                reasoning_tokens=0, elapsed_s=0.0, _prev_dt=None)
        b = buckets[key]
        b["rounds"] += 1
        b["prompt_tokens"] += prompt
        b["cached_tokens"] += cached
        b["completion_tokens"] += out
        b["reasoning_tokens"] += reas
        b["tokens"] += prompt + out
        if dt is not None and b["_prev_dt"] is not None:
            gap = max(0.0, (dt - b["_prev_dt"]).total_seconds())
            b["elapsed_s"] += min(gap, max_step_gap)
        if dt is not None:
            b["_prev_dt"] = dt
    result = []
    for b in buckets.values():
        b.pop("_prev_dt", None)
        b["elapsed_s"] = round(b["elapsed_s"], 3)
        result.append(b)
    return detected, result

def usage_fields(usage):
    """Numeric compatibility view for old callers. Run observations preserve nulls."""
    values = counts(usage if isinstance(usage, dict) else {})
    return {key: values[key] or 0 for key in ("tokens", *TOKEN_FIELDS)}

LEDGER_FIELDS = {"ts", "card", "cards", "module", "target", "stage", "role", "backend", "model",
                 "cache_write_tokens", "ttl_30m_tokens", "ttl_12h_tokens", "same_family", "same_provider",
                 "permissions_verified", "review_mode", "input_sha256",
                 "reasoning_effort", "outcome", "rounds", "tokens", *TOKEN_FIELDS, "elapsed_s", "independence",
                 "kind", "run_id", "event_id", "session_id", "step_index", "retry_of", "parent_id",
                 "started_at", "ended_at", "exit_code", "server_model", "server_effort",
                 "usage_status", "usage_note", "counter_start", "counter_end", "generation",
                 "source_sha256", "stdin_sha256", "stdout_sha256", "stderr_sha256", "resource_scope",
                 "user_time_ns", "kernel_time_ns", "read_ops", "write_ops", "other_ops", "read_bytes",
                 "write_bytes", "other_bytes", "human_complete", "evidence", "observed_session",
                 "attempt", "candidate", "blocked", "version", "wire_model", "warning_count", "user_step"}
_ledger_lock = threading.Lock()

def _metadata(entry):
    clean = {k: v for k, v in entry.items() if k in LEDGER_FIELDS and
             isinstance(v, (str, int, float, bool, type(None)))}
    cards = entry.get("cards")
    if isinstance(cards, list) and all(isinstance(card, str) and card.strip() for card in cards):
        clean["cards"] = cards
    return clean

@contextmanager
def _run_lock(path):
    """Serialize the read/check/append transaction across workers and processes."""
    with _ledger_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            yield  # closing the handle releases the lock, even on error

def append_run_entries(path, entries):
    """Reject conflicts before writing any part of a replay. Ignore exact duplicates."""
    path = Path(path)
    with _run_lock(path):
        saved = load_ledger(path, strict=True)
        known = {row["event_id"]: row for row in saved}
        if len(known) != len(saved) or any(old["run_id"] != path.parent.name for old in saved):
            raise ValueError("existing ledger has duplicate event IDs or a different run ID")
        steps = {(r.get("session_id"), r.get("step_index")) for r in saved if r.get("kind") == "host"}
        calls = {}
        for old in saved:
            if old.get("kind") == "call" and old.get("session_id"):
                calls.setdefault(old["session_id"], []).append(old)
        hosts = {sid for sid, _ in steps}
        pending = []
        for entry in entries:
            row = _metadata(entry)
            if not row.get("event_id") or row.get("run_id") != path.parent.name:
                raise ValueError("missing event ID or mismatched run ID")
            if any(isinstance(v, str) and not v.isprintable() for v in [*row.values(), *row.get("cards", [])]):
                raise ValueError("metadata labels must be single-line printable identifiers")
            previous = known.get(row["event_id"])
            if previous is not None:
                row.setdefault("ts", previous.get("ts"))
                if row != previous:
                    raise ValueError("conflicting event ID: " + row["event_id"])
                continue
            row.setdefault("ts", datetime.now(timezone.utc).isoformat())
            if row.get("retry_of") is not None:
                parent = known.get(row["retry_of"], {})
                if (parent.get("kind") != "call" or row.get("kind") != "call"
                        or row.get("role") != parent.get("role")):
                    raise ValueError("--retry-of must name an earlier call for this role in the same run")
            if row.get("kind") in {"start", "finish"} and any(
                    old.get("kind") == row["kind"] for old in known.values()):
                raise ValueError("duplicate run boundary")
            sid = row.get("session_id")
            if sid and row.get("kind") == "host":
                step = (sid, row["step_index"])
                if sid in calls or step in steps:
                    raise ValueError("duplicate host step or mixing host and external usage")
                steps.add(step)
                hosts.add(sid)
            if sid and row.get("kind") == "call":
                if sid in hosts:
                    raise ValueError("cannot mix host and external usage for the same session")
                for old in calls.setdefault(sid, []):
                    if "codex-exec" in (row.get("backend"), old.get("backend")):
                        raise ValueError("duplicate CLI thread")
                    if (row.get("generation") == old.get("generation")
                            and None not in (row.get("counter_start"), row.get("counter_end"),
                                             old.get("counter_start"), old.get("counter_end"))
                            and max(row["counter_start"], old["counter_start"])
                            < min(row["counter_end"], old["counter_end"])):
                        raise ValueError("overlapping cumulative usage intervals")
                calls[sid].append(row)
            known[row["event_id"]] = row
            pending.append(row)
        if pending:
            data = "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in pending)
            with path.open("a+b") as log:
                if log.tell():
                    log.seek(-1, 2)
                    if log.read(1) != b"\n":
                        data = "\n" + data
                log.write(data.encode("utf-8"))
        return sum(r["kind"] != "host_boundary" for r in pending)

def append_ledger_entry(path, entry, enabled=True):
    if not enabled:
        return
    if entry.get("run_id"):
        return append_run_entries(path, [entry])
    clean = _metadata(entry)
    clean.setdefault("ts", datetime.now(timezone.utc).isoformat())
    path = Path(path)
    with _ledger_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(clean, ensure_ascii=False) + "\n")

def load_ledger(path, since=None, *, strict=False):
    path = Path(path)
    rows = []
    if path.is_file():
        for number, line in enumerate(read_text(path).splitlines(), 1):
            try:
                row = json.loads(line)
                if strict and (not isinstance(row, dict) or not all(
                        isinstance(row.get(k), str) and row[k] for k in ("kind", "event_id", "run_id"))):
                    raise ValueError("invalid run event")
                if isinstance(row, dict) and (since is None or str(row.get("ts", ""))[:10] >= str(since)):
                    rows.append(row)
            except ValueError:
                if strict:
                    raise ValueError(f"invalid ledger row {number}") from None
                continue
    return rows

def lake_environment(lake):
    env = dict(os.environ)
    path = Path(lake)
    if path.is_absolute():
        env["PATH"] = str(path.parent) + os.pathsep + env.get("PATH", "")
    return env

def run_lean(lake, lean_dir, code, timeout=120, *, cfg=None, stage="check"):
    if lake is None:
        raise RuntimeError("Lake not found; set --lake or FORMALIZER_LAKE")
    if timeout is not None and timeout <= 0:
        timeout = None
    command = [str(lake), "env", "lean", "--stdin"]
    options = dict(input=code, cwd=lean_dir, env=lake_environment(lake), capture_output=True,
                   encoding="utf-8", errors="replace", timeout=timeout, shell=False)
    if getattr(cfg, "run_id", None):
        if __package__:
            from ._lean_metrics import measured_lean
        else:
            from _lean_metrics import measured_lean
        return measured_lean(cfg, stage, command, **options)
    return subprocess.run(command, **options)

if __name__ == "__main__":
    utf8_stdout()
    argparse.ArgumentParser(description=__doc__).parse_args()
