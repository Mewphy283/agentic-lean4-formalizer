"""Check a trusted, predeclared interface against compiled declarations."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

if __package__:
    from ._common import literature_blocks, run_lean
else:
    from _common import literature_blocks, run_lean


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_contract(path, pin, decls):
    raw = path.read_bytes()
    actual = hashlib.sha256(raw).hexdigest()
    if pin and actual != pin.lower():
        raise ValueError("contract fingerprint changed")
    doc = json.loads(raw)
    if not isinstance(doc, dict) or not isinstance(doc.get("targets"), list) or not doc["targets"]:
        raise ValueError("expected a nonempty targets list")
    for key in ("version", "scope", "inputs"):
        if not isinstance(doc.get(key), str) or not doc[key].strip():
            raise ValueError("missing contract " + key)
    seen = set()
    for target in doc["targets"]:
        if not isinstance(target, dict):
            raise ValueError("invalid target")
        for key in ("name", "module", "type", "use_type", "use_term"):
            value = target.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"missing {key}, return to the author")
            if re.search(r"\b(?:sorry|admit|sorryAx)\b|--|/-|[\r\n]", value):
                raise ValueError("contract fields require single-line, placeholder-free expressions")
        name, mod = target["name"], target["module"]
        for key in ("open", "open_scoped", "universes"):
            labels = target.get(key, [])
            if not isinstance(labels, list) or not all(
                    isinstance(v, str) and re.fullmatch(r"[^\W\d][\w']*(?:\.[^\W\d][\w']*)*", v)
                    for v in labels):
                raise ValueError("expected a list of Lean identifiers in " + key)
        if not all(re.fullmatch(r"[^\W\d][\w']*(?:\.[^\W\d][\w']*)*", s) for s in (name, mod)):
            raise ValueError("expected qualified Lean identifiers")
        if name in seen or name not in decls.get(mod.replace(".", "/") + ".lean", set()):
            raise ValueError(f"duplicate or unlinked target: {name} in {mod}")
        seen.add(name)
        if not re.search(r"(?<![\w.])\$decl(?![\w'])", target["use_term"]):
            raise ValueError("use_term must apply $decl")
    return doc, actual


def metadata(target):
    name = target["name"]
    return f"""set_option pp.universes true in
set_option pp.explicit true in
#check @{name}
run_cmd do
  let info ← Lean.getConstInfo `{name}
  Lean.logInfo m!"interface {name} type references {{info.type.getUsedConstants}}"
  if let some body := info.value? (allowOpaque := true) then
    Lean.logInfo m!"interface {name} body references {{body.getUsedConstants}}"
  else
    Lean.logInfo "interface {name} body unavailable"
"""


def downstream(target):
    # This file never imports the blueprint root, other targets or Lean for convenience.
    name = target["name"]
    use = target["use_term"].replace("$decl", name)
    header = "".join(cmd+" "+" ".join(target[key])+"\n"
                     for key, cmd in (("universes","universe"), ("open","open"), ("open_scoped","open scoped"))
                     if target.get(key))
    return (f'import {target["module"]}\n'
            f'{header}set_option autoImplicit false\n'
            f'example : ({target["type"]}) := @{name}\n'
            f'example : ({target["use_type"]}) := {use}\n')


def import_probe(lib):
    return f"""run_cmd do
  for mod in (← Lean.getEnv).header.moduleNames do
    if (`{lib}).isPrefixOf mod then Lean.logInfo m!"project-module {{mod}}" """


def snapshot(cfg, probe):
    # Use the actual imported library modules, including the root for integration.
    modules = re.findall(r"(?m)^project-module ([\w']+(?:\.[\w']+)*)$", probe)
    if not modules or any(m.split(".")[0] != cfg.lean_lib for m in modules):
        raise ValueError("missing or invalid imported library snapshot")
    paths = (m.replace(".", "/") + ".lean" for m in modules)
    return {p: digest(cfg.lean_dir/p) for p in paths}


def environment(root):
    files = ("lean-toolchain", "lakefile.lean", "lakefile.toml", "lake-manifest.json")
    return {p: digest(root/p) for p in files if (root/p).is_file()}


def card_digest(cfg, card):
    data = [card[k] for k in ("id", "kind", "status", "assumptions", "statement", "decls")]
    data.append(literature_blocks(card["id"], cfg))
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def check(cfg, lake, contract, probe, timeout, cards, card_id):
    doc, sha = contract
    root = cfg.lean_dir
    result = dict(version=doc["version"], contract_sha256=sha, scope=doc["scope"],
                  build="passed", provenance_and_axioms="passed", allowed_axioms=cfg.lean.allowed_axioms,
                  project_sources=snapshot(cfg, probe), verified_card=card_id,
                  cards={key: card_digest(cfg, card) for key, card in cards.items()},
                  inputs=doc["inputs"], mathematical_review="pending",
                  environment=environment(root),
                  targets=[], probe=probe, passed=True)
    for target in doc["targets"]:
        rel = target["module"].replace(".", "/") + ".lean"
        code = downstream(target)
        data = dict(name=target["name"], module=target["module"], source_sha256=digest(root/rel),
                    downstream=code, downstream_sha256=hashlib.sha256(code.encode()).hexdigest())
        artifact = root/".lake"/"build"/"lib"/"lean"/Path(rel).with_suffix(".olean")
        data["olean_sha256"] = digest(artifact) if artifact.is_file() else None
        try:
            run = run_lean(lake, root, code, timeout=timeout, cfg=cfg, stage="downstream")
            log = run.stdout + run.stderr
            data.update(exit_code=run.returncode, log=log, passed=run.returncode == 0 and
                        not re.search(r"uses ['`]sorry|declaration uses .sorry", log))
        except (OSError, subprocess.TimeoutExpired) as exc:
            data.update(passed=False, exit_code=None, log=type(exc).__name__)
        result["targets"].append(data)
        result["passed"] &= data["passed"]
        print(f'{target["name"]}: downstream {"passed" if data["passed"] else "failed"}')
        if not data["passed"]:
            print(data["log"])
    return result
