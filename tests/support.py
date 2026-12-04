"""Shared test helpers; all scratch files stay within the checkout."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MINI = ROOT / "examples" / "mini-blueprint"
YONEDA = ROOT / "examples" / "yoneda-blueprint"
AUDIT = ROOT / "examples" / "audit-demo"
DEFECTS = ("vacuous-structure", "smuggled-assumption", "quantifier-swap",
           "strictness-drift", "input-scope-drift", "missing-naturality")


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="formalizer-test-", dir=ROOT)
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)

    def copy_example(self, example, name=None):
        dest = self.work / (name or example.name)
        shutil.copytree(example, dest, ignore=shutil.ignore_patterns(".lake", ".formalizer", "lake-manifest.json"))
        return dest

    def cli(self, script, *args, expected=0, env=None):
        clean = dict(os.environ)
        for role in ("DRAFTER", "PROVER", "AUDITOR"):
            clean.pop(role + "_BASE_URL", None)
            clean.pop(role + "_API_KEY", None)
        clean.update(env or {})
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / (script + ".py")), *map(str, args)],
            cwd=ROOT, env=clean, encoding="utf-8", errors="replace",
            capture_output=True, timeout=180,
        )
        self.assertEqual(result.returncode, expected,
                         f"{script} returned {result.returncode}\n{result.stdout}\n{result.stderr}")
        return result
