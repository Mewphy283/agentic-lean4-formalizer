"""Offline process observations using synthetic commands and isolated ledgers."""
from datetime import datetime, timedelta
import hashlib
import os
import subprocess
import sys
from unittest.mock import patch

from support import WorkspaceTest
from scripts import _common, _lean_metrics
from scripts._lean_metrics import measured_lean


class LeanMetricTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.cfg = _common.load_config(root_override=self.work, run_id="test-run")
        self.cfg.lean_dir.mkdir(parents=True)

    def rows(self):
        return _common.load_ledger(self.cfg.ledger_path)

    def test_verify_cli_records_build_and_probe_only_with_run_id(self):
        # Python acts as Lake, running one scratch script for each subcommand.
        self.cfg.math_dir.mkdir(parents=True)
        build = self.cfg.lean_dir / "build"
        build.write_text("print('synthetic build')", encoding="utf-8")
        (self.cfg.lean_dir / "env").write_text(
            "import sys\nassert sys.argv[1:] == ['lean', '--stdin']\n"
            "assert sys.stdin.read().startswith('import Lean')\nprint('synthetic probe')",
            encoding="utf-8")
        args = ("--root", self.work, "--lake", sys.executable)
        baseline = self.cli("verify", *args)
        self.assertFalse(self.cfg.ledger_path.exists())
        args += ("--run-id", self.cfg.run_id)
        self.assertEqual(self.cli("verify", *args).stdout, baseline.stdout)
        build.write_text("raise SystemExit(9)", encoding="utf-8")
        self.cli("verify", *args, expected=1)
        rows = self.rows()
        self.assertEqual([(r["stage"], r["outcome"], r["exit_code"]) for r in rows],
                         [("build", "completed", 0), ("probe", "completed", 0), ("build", "error", 9)])
        self.assertEqual(len({r["event_id"] for r in rows}), 3)
        self.assertIsNone(rows[0]["stdin_sha256"])
        self.assertRegex(rows[1]["stdin_sha256"], r"^[a-f0-9]{64}$")
        self.assertNotIn("synthetic", self.cfg.ledger_path.read_text(encoding="utf-8"))
        self.assertFalse((self.work / ".formalizer" / "ledger.jsonl").exists())

    def test_text_streams_hashed_without_command_paths_or_contents(self):
        cmd = [sys.executable, "-X", "utf8", "-c",
               "import sys; print(sys.stdin.read()); print('sample error', file=sys.stderr)"]
        result = measured_lean(self.cfg, "probe", cmd, cwd=self.work, input="sample ∀",
                               capture_output=True, encoding="utf-8", errors="replace", shell=False)
        self.assertIsInstance(result, subprocess.CompletedProcess)
        self.assertEqual((result.stdout, result.stderr), ("sample ∀\n", "sample error\n"))
        row, = self.rows()
        self.assertEqual((row["kind"], row["run_id"]), ("lean", self.cfg.run_id))
        self.assertRegex(row["event_id"], r"^[0-9a-f]{32}$")
        self.assertGreaterEqual(row["elapsed_s"], 0)
        for key in ("started_at", "ended_at"):
            self.assertEqual(datetime.fromisoformat(row[key]).utcoffset(), timedelta())
        for name, value in zip(("stdin", "stdout", "stderr"), ("sample ∀", result.stdout, result.stderr)):
            self.assertEqual(row[name + "_sha256"], hashlib.sha256(value.encode()).hexdigest())
        for private in ("sample", self.work.name, sys.executable, "import sys"):
            self.assertNotIn(private, " ".join(map(str, row.values())))
        if os.name == "nt" and sys.implementation.name == "cpython":
            self.assertEqual(row["resource_scope"], "windows_direct_process")
            for key in ("user_time_ns", "kernel_time_ns", "read_ops", "write_ops", "other_ops",
                        "read_bytes", "write_bytes", "other_bytes"):
                self.assertGreaterEqual(row[key], 0)

    def test_nonzero_exit_and_check_preserve_bytes_and_record_once_per_attempt(self):
        cmd = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff'); sys.exit(7)"]
        opts = dict(input=b"", capture_output=True, cwd=self.work)
        self.assertEqual(measured_lean(self.cfg, "probe", cmd, **opts).returncode, 7)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            measured_lean(self.cfg, "probe", cmd, check=True, **opts)
        self.assertEqual((raised.exception.returncode, raised.exception.stdout), (7, b"\xff"))
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual((row["outcome"], row["exit_code"]), ("error", 7))
            self.assertEqual(row["stdout_sha256"], hashlib.sha256(b"\xff").hexdigest())
            self.assertEqual(row["stderr_sha256"], hashlib.sha256(b"").hexdigest())
            self.assertEqual(row["stdin_sha256"], row["stderr_sha256"])

    def test_timeout_and_launch_failure_keep_unknowns_and_propagate(self):
        cmd = [sys.executable, "-c", "import time; time.sleep(20)"]
        with self.assertRaises(subprocess.TimeoutExpired):
            measured_lean(self.cfg, "probe", cmd, cwd=self.work, capture_output=True, timeout=0.1)
        with self.assertRaises(FileNotFoundError):
            measured_lean(self.cfg, "build", [self.work / "missing-executable"])
        timeout, missing = self.rows()
        self.assertEqual((timeout["outcome"], timeout["exit_code"]), ("timeout", None))
        self.assertEqual((missing["outcome"], missing["exit_code"]), ("error", None))
        self.assertEqual(missing["resource_scope"], "unavailable")
        for key in ("stdout_sha256", "stderr_sha256", "user_time_ns", "read_bytes"):
            self.assertIsNone(missing[key])
        self.assertNotIn("missing-executable", str(missing))

    def test_unavailable_counters_and_uncaptured_streams_are_null(self):
        with patch.object(_lean_metrics, "_windows_counters", side_effect=OSError):
            measured_lean(self.cfg, "probe", [sys.executable, "-c", "pass"], cwd=self.work)
        row, = self.rows()
        self.assertEqual(row["resource_scope"], "unavailable")
        for key in ("stdout_sha256", "stderr_sha256", "read_ops", "write_bytes", "kernel_time_ns"):
            self.assertIsNone(row[key])

    def test_invalid_kwargs_and_ledger_failure_preserve_original_exception(self):
        for kwargs in (dict(stdin=subprocess.PIPE, input=b"test"),
                       dict(stdout=subprocess.PIPE, capture_output=True)):
            with self.assertRaises(ValueError):
                measured_lean(self.cfg, "probe", [sys.executable, "-c", "pass"], **kwargs)
        with patch.object(_common, "append_ledger_entry", side_effect=OSError):
            with self.assertRaises(FileNotFoundError):
                measured_lean(self.cfg, "build", [self.work / "missing-executable"])
        self.assertEqual([r["outcome"] for r in self.rows()], ["error", "error"])
