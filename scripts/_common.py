"""Shared configuration, source inspection, backend and metadata tools."""
from __future__ import annotations
import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

DEFAULTS = tomllib.loads((Path(__file__).resolve().parent.parent /
                          "formalizer.example.toml").read_text(encoding="utf-8-sig"))
LINK_RE = re.compile(r'\[([^\]\n]*)\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+"[^"]*")?\s*\)')
NAME = r"[\w'][\w'.]*"
DECL_RE = re.compile(rf"^\s*(?:@\[[^\]]+\]\s*)*(?:(?:public|private|protected|noncomputable|nonrec|unsafe)\s+)*(theorem|lemma|def|abbrev|structure|class|inductive|instance)\s+({NAME})")
COVERAGE = {"full", "partial", "input", "setting"}

def utf8_stdout():
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")

def add_config_args(parser):
    parser.add_argument("--config", type=Path)
    parser.add_argument("--root", type=Path)

def _merge(dst, src):
    for key, value in src.items():
        if key != "params" and isinstance(value, dict) and isinstance(dst.get(key), dict):
            _merge(dst[key], value)
        else:
            dst[key] = copy.deepcopy(value)

def _namespace(value):
    if isinstance(value, dict):
        return SimpleNamespace(**{k: (v if k == "params" else _namespace(v))
                                  for k, v in value.items()})
    return value

def load_config(config_path: Path | None = None, root_override: Path | None = None):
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
                and re.fullmatch(NAME, name)):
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
    return dict(id=path.stem, cat=path.parent.name, title=title[1].strip() if title else path.stem,
                kind=scalar("kind"), status=scalar("status"),
                formalize=scalar("formalize"), coverage=cov[1] if cov else "open",
                assumptions=section("Assumptions"), statement=section("Statement"),
                proof=section("Proof"), lean=lean, decls=extract_lean_links(lean, path, cfg),
                links=list(dict.fromkeys(links)), math_deps=list(dict.fromkeys(math_deps)))

def card_files(directory):
    return sorted(Path(directory).rglob("*.md"))

def resolve_card(cfg, card):
    candidate = Path(card)
    if candidate.is_file():
        return candidate.resolve()
    matches = [p for p in card_files(cfg.math_dir) if p.stem == card]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one math card: {card}")
    return matches[0]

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

def strip_lean_comments(code):
    """Mask comments while preserving line numbers and string contents."""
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
                quoted = True
            i += 1
    return "".join(out)

def source_declarations(lean_file):
    """Heuristic declaration blocks with qualified names and boundaries."""
    lines = strip_lean_comments(read_text(lean_file)).splitlines()
    stack, starts = [], []
    boundary = re.compile(r"^(?:namespace|section|end|variable|universe|open|(?:local |scoped )?notation|import|public import|set_option|attribute|#\w+)\b")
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

def check_auditor_independence(cfg, allow_same=False):
    sources = set(role_models(cfg.roles.drafter) + role_models(cfg.roles.prover))
    if getattr(cfg.roles.auditor, "model", None) in sources:
        if not allow_same:
            raise IndependenceError("auditor model overlaps with a drafting or proving model")
        return "degraded"
    return "independent"

def call_role_backend(cfg, role, prompt, *, backend=None, model=None, env=None, params=None, timeout=180):
    """Return (response text, usage dictionary); never echo credentials."""
    selected = getattr(cfg.roles, role)
    backend = backend or selected.backend
    models = role_models(selected)
    model = model or (models[0] if models else "")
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
        headers = {"Content-Type": "application/json"}
        key = env.get(getattr(selected, "api_key_env", ""), "")
        if key:
            headers["Authorization"] = "Bearer " + key
        request = urllib.request.Request(endpoint, json.dumps(body).encode(), headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if not stream:
                data = json.load(response)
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
                if data.get("usage"):
                    usage = data["usage"]
                for choice in data.get("choices", []):
                    chunks.append(choice.get("delta", {}).get("content") or "")
            return "".join(chunks), usage
    if backend == "cli":
        argv = getattr(selected, "argv", [])
        if not argv:
            raise ValueError("CLI argv is not configured")
        prompt_file = None
        try:
            if any("{prompt_file}" in arg for arg in argv):
                directory = cfg.root_dir / ".formalizer"
                directory.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                                 delete=False, suffix=".md") as f:
                    f.write(prompt)
                    prompt_file = Path(f.name)
            command = [arg.replace("{model}", model).replace("{prompt_file}", str(prompt_file or ""))
                       for arg in argv]
            proc = subprocess.run(command, input=None if prompt_file else prompt, shell=False,
                                  cwd=cfg.root_dir, env=env, encoding="utf-8", errors="replace",
                                  capture_output=True, timeout=timeout)
            if proc.returncode:
                raise RuntimeError(f"CLI backend failed (exit {proc.returncode})")
            return proc.stdout, {}
        finally:
            if prompt_file:
                prompt_file.unlink(missing_ok=True)
    raise ValueError("unknown backend")

LEDGER_FIELDS = {"ts", "card", "module", "target", "stage", "role", "backend", "model",
                 "outcome", "rounds", "tokens", "elapsed_s", "independence"}
_ledger_lock = threading.Lock()

def append_ledger_entry(path, entry, enabled=True):
    if not enabled:
        return
    clean = {k: v for k, v in entry.items() if k in LEDGER_FIELDS and
             isinstance(v, (str, int, float, bool, type(None)))}
    clean.setdefault("ts", datetime.now(timezone.utc).isoformat())
    path = Path(path)
    with _ledger_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(clean, ensure_ascii=False) + "\n")

def load_ledger(path, since=None):
    path = Path(path)
    rows = []
    if path.is_file():
        for line in read_text(path).splitlines():
            try:
                row = json.loads(line)
                if isinstance(row, dict) and (since is None or str(row.get("ts", ""))[:10] >= str(since)):
                    rows.append(row)
            except ValueError:
                continue
    return rows

def lake_environment(lake):
    env = dict(os.environ)
    path = Path(lake)
    if path.is_absolute():
        env["PATH"] = str(path.parent) + os.pathsep + env.get("PATH", "")
    return env

def run_lean(lake, lean_dir, code, timeout=120):
    if lake is None:
        raise RuntimeError("Lake not found; set --lake or FORMALIZER_LAKE")
    return subprocess.run([str(lake), "env", "lean", "--stdin"], input=code,
                          cwd=lean_dir, env=lake_environment(lake), capture_output=True, encoding="utf-8",
                          errors="replace", timeout=timeout, shell=False)

if __name__ == "__main__":
    utf8_stdout()
    argparse.ArgumentParser(description=__doc__).parse_args()
