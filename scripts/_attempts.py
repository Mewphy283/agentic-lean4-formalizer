"""Private, opt-in repair artifacts. Never copy these into a usage ledger."""
from difflib import unified_diff
from hashlib import sha256
import json
import time
import uuid


def fingerprint(source):
    return sha256(source.encode()).hexdigest() if source is not None else None


class Attempts:
    def __init__(self, args, model, run_id):
        self.root = args.evidence_dir
        self.author = dict(role=args.role, model=model, run_id=run_id)
        self.calls = 0
        self.sources = {}
        self.max_calls = args.max_calls
        self.max_sources = args.max_sources
        self.deadline = time.monotonic() + args.time_budget if args.time_budget else None
        self.errors = {}
        self.handoff = args.export_stuck
        if self.handoff:
            if self.handoff.is_dir() or not self.handoff.suffix:
                self.handoff = self.handoff / "stuck.md"
            if self.handoff.exists():
                raise ValueError("choose a fresh --export-stuck path")
            if self.root and self.root.resolve() == self.handoff.resolve():
                raise ValueError("evidence and handoff paths must differ")
        if self.root:
            self.root.mkdir(parents=True, exist_ok=False)

    def reserve(self, count):
        if self.deadline and time.monotonic() >= self.deadline:
            return []
        if self.max_calls:
            count = min(count, self.max_calls - self.calls)
        if self.max_sources:
            count = min(count, self.max_sources - len(self.sources))
        self.calls += count
        return [uuid.uuid4().hex for _ in range(count)]

    def save(self, request, stage, target, source, parent=None, previous=None,
             fragment=None, status="empty", diagnostic=""):
        sha = fingerprint(source)
        duplicate = self.sources.get(sha)
        if sha and stage != "input":
            self.sources.setdefault(sha, request)
        if self.root:
            record = dict(self.author, request=request, stage=stage, target=target,
                          parent_request=previous, parent_sha256=fingerprint(parent),
                          source_sha256=sha, duplicate_of=duplicate, fragment=fragment,
                          status=self.errors.get(request, status), diagnostic=diagnostic,
                          diagnostic_sha256=fingerprint(diagnostic))
            for body in (parent, source):
                if body is not None:
                    path = self.root / (fingerprint(body) + ".lean")
                    if not path.exists():
                        path.write_bytes(body.encode())
            if parent is not None and source is not None:
                record["diff"] = "".join(unified_diff(parent.splitlines(True), source.splitlines(True),
                                                       fromfile="parent", tofile="candidate"))
            with (self.root / (request + ".json")).open("x", encoding="utf-8") as f:
                json.dump(record, f, ensure_ascii=False, indent=2)

    def export(self, text):
        if self.handoff:
            self.handoff.parent.mkdir(parents=True, exist_ok=True)
            with self.handoff.open("x", encoding="utf-8") as f:
                f.write("# Proof escalation handoff\n\n" + text + "\n")


def failure(request, fragment, error):
    # Keep exactly one paired edit + diagnostic in the next prompt.
    return (f"Request: {request}\nRejected fragment:\n{fragment[:3500]}\n"
            f"Last error:\n{error[:2500]}\nMake the smallest local repair. Preserve the interface.")
