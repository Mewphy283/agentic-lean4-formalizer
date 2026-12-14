"""Exercise the actual measurement commands using only isolated, local inputs."""
import io
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from support import WorkspaceTest
from scripts import _common as common, lean_worker, run_role
from scripts.coverage_audit import run_metrics


def stream(thread="thread", complete=True):
    events = [{"type": "thread.started", "thread_id": thread}, {"type": "turn.started"},
              {"type": "error", "message": "private warning"},
              {"type": "item.completed", "item": {"type": "reasoning", "text": "private reasoning"}}]
    if complete:
        reply = dict(input_tokens=13, cached_input_tokens=10, output_tokens=4, reasoning_output_tokens=2)
        events += [{"type": "item.completed", "item": {"type": "agent_message", "text": "trivial"}},
                   {"type": "turn.completed", "usage": reply}]
    return "".join(json.dumps(row) + "\n" for row in events)


class CollectionTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.cfg = common.load_config(root_override=self.work, run_id="demo")
        self.args = ("--root", self.work, "--run-id", self.cfg.run_id)
        self.ledger = self.cfg.ledger_path
        self.file = self.work / "in.md"
        self.file.write_text("private prompt", encoding="utf-8")

    def record(self, role, *args, expected=0):
        return self.cli("run_role", *self.args, "--record-only", "--role", role,
                        *args, expected=expected).stdout

    def report(self):
        return json.loads(self.cli("coverage_audit", *self.args, "--ledger", "--json").stdout)["observations"]

    def test_host_and_review_reimport(self):
        log = self.work / "host.jsonl"
        def add(*rows):
            with log.open("a", encoding="utf-8") as file:
                for row in rows:
                    print(json.dumps(row), file=file)
        step = dict(type="PLANNER_RESPONSE", step_index=1, model="host-high",
                    input_tokens=1, cache_read_tokens=12, output_tokens=3, text="private transcript")
        add(dict(type="USER_INPUT", step_index=0), step)
        args = ("orchestrator", "--from-transcript", log, "--session-id", "s", "--user-step", "0")
        self.record(*args, "--dry-run")
        self.assertFalse(self.ledger.exists())
        self.assertIn("EOF", self.record(*args))
        add(dict(step, step_index=2))
        self.assertIn("1 new event", self.record(*args))
        self.assertFalse(self.report()["host_windows"][0]["closed_by_next_user"])
        add(dict(type="USER_INPUT", step_index=3), dict(step, step_index=4))
        self.assertIn("0 new event", self.record(*args))
        before = self.ledger.read_bytes()
        self.assertIn("0 new event", self.record(*args))
        self.assertEqual(before, self.ledger.read_bytes())
        self.record("orchestrator", "--event", "decision", "--event-id", "d", "--session-id", "s",
                    "--stage", "self", "--target", "question", "--outcome", "partial", "--evidence", "e")
        result = self.report()
        self.assertEqual(result["host_windows"], [dict(session_id="s",user_step=0,steps=2,
                                                       last_step=2,closed_by_next_user=True)])
        self.assertEqual(result["usage"]["visible"]["tokens"], 32)
        self.assertEqual(result["usage"]["missing"]["reasoning_tokens"], 2)
        self.assertNotIn("private", self.ledger.read_text(encoding="utf-8"))
        self.assertFalse((self.work / ".formalizer/ledger.jsonl").exists())
        self.record(*args, "--model", "other", expected=2)
        self.record(*args, "--card", "mismatch", expected=2)
        self.assertEqual(self.report(), result)

    def test_interventions_and_boundaries(self):
        self.record("orchestrator", "--event", "start", "--at", "2026-01-01T00:00:00Z")
        args = ("human", "--event-id", "vote", "--stage", "clarification", "--target", "q",
                "--outcome", "accepted", "--evidence", "note", "--at", "2026-01-01T00:00:02Z")
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda _: self.record(*args), range(3)))
        self.assertEqual(self.report()["human"]["visible"], 1)
        self.assertIsNone(self.report()["human"]["count"])
        self.record("orchestrator", "--event", "finish", "--human-complete",
                    "--at", "2026-01-01T00:00:10Z", "--outcome", "partial")
        self.assertEqual(self.report()["human"]["count"], 1)
        self.assertEqual(self.report()["timing"]["wall_s"], 10)
        self.record("orchestrator", "--event", "finish", "--outcome", "changed", expected=2)

    def test_counter_ranges_and_timeout(self):
        base = ("prover", "--session-id", "s", "--generation", 0, "--event-id")
        def counter(eid, start, end, *args, expected=0, thread="s"):
            self.record(*base, eid, "--observed-session", thread, "--counter-start", start,
                        "--counter-end", end, *args, expected=expected)
        counter("first", 100, 160, "--outcome", "timeout")
        counter("second", 160, 210, "--retry-of", "first")
        counter("orphan", 210, 220, "--retry-of", "absent", expected=2)
        counter("self", 210, 220, "--retry-of", "self", expected=2)
        counter("overlap", 110, 190, expected=2)
        counter("wrong", 210, 450, thread="other")
        counter("reset", 210, 20)
        self.record("prover", "--event-id", "zero", "--tokens", 0)
        self.record("prover", "--event-id", "none", "--outcome", "timeout")
        usage = self.report()["usage"]
        self.assertEqual(usage["visible"]["tokens"], 110)
        self.assertEqual(usage["status"], {"partial": 1, "known": 2, "unknown": 3})
        self.assertEqual(usage["retries"], 1)
        self.assertEqual(usage["outcomes"]["timeout"], 2)
        self.assertIsNone(self.report()["timing"]["timeout_union_s"])

    def test_external_cli_same_thread_once(self):
        log = self.work / "reply.jsonl"
        log.write_text(stream(), encoding="utf-8")
        args = ("prover", "--from-codex-json", log, "--event-id")
        self.record(*args, "one")
        self.record(*args, "one")
        self.record(*args, "another", expected=2)
        self.record(*args, "bad", "--session-id", "other", expected=2)
        self.record(*args, "bad", "--tokens", 10, expected=2)
        self.assertEqual(self.report()["usage"]["visible"]["tokens"], 17)
        self.assertNotIn("private", self.ledger.read_text(encoding="utf-8"))

    def test_codex_runner_and_worker(self):
        command = ["codex", "exec", "--sandbox=read-only", "-m", "{model}", "--effort=high", "-"]
        out = self.work / "out.md"
        for app, role in [(run_role, "prover"), (lean_worker, "drafter")]:
            selected = getattr(self.cfg.roles, role)
            selected.backend, selected.argv = "cli", command.copy()
            cli = ["runner", "--role", role, "--run-id", "demo", "--effort", "ultra"]
            if app is run_role:
                cli += ["--input", str(self.file), "--out", str(out)]
            else:
                cli += ["--file", str(out), "--spec", str(self.file), "--mode", "draft"]
            proc = subprocess.CompletedProcess([], 0, stream(role), "private stderr")
            with (patch.object(sys, "argv", cli), patch.object(app, "utf8_stdout"),
                  patch.object(app, "load_config", return_value=self.cfg),
                  patch.object(lean_worker, "find_lake", return_value="lake"),
                  patch.object(lean_worker, "local_check", return_value=(True, "", "")),
                  patch("sys.stdout", io.StringIO()),
                  patch.object(common.subprocess, "run", return_value=proc) as run):
                self.assertEqual(app.main(), 0)
                argv = run.call_args.args[0]
                self.assertEqual(argv[:4], ["codex", "exec", "--json", "--sandbox=read-only"])
                self.assertEqual(argv[-2:], ["--effort=ultra", "-"])
            self.assertEqual(selected.argv, command)
        self.assertIn("trivial", out.read_text(encoding="utf-8"))
        self.assertNotIn("thread.started", out.read_text(encoding="utf-8"))
        rows = common.load_ledger(self.ledger, strict=True)
        self.assertEqual([r["kind"] for r in rows], ["call", "result"] * 2)
        self.assertEqual(rows[0]["parent_id"], rows[1]["event_id"])
        self.assertEqual(rows[0]["reasoning_effort"], "ultra")
        self.assertIsNone(rows[0]["server_effort"])
        self.assertEqual(rows[0]["warning_count"], 1)
        self.assertEqual(run_metrics(rows)["usage"]["visible"]["tokens"], 34)
        self.assertNotIn("private", self.ledger.read_text(encoding="utf-8"))

    def test_cli_no_receipt_and_timeout(self):
        role = self.cfg.roles.prover
        role.argv = ["codex.cmd", "exec", "--model", "{model}", "-"]
        expired = subprocess.TimeoutExpired([], 1, output=stream(complete=False).encode())
        with patch.object(common.subprocess, "run", side_effect=expired), self.assertRaises(subprocess.TimeoutExpired):
            common.call_role_backend(self.cfg, "prover", "private", env={})
        role.argv = ["tool", "exec", "-"]
        with patch.object(common.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "ok", "")) as run:
            self.assertEqual(common.call_role_backend(self.cfg, "prover", "private", env={}), ("ok", {}))
            self.assertEqual(run.call_args.args[0], role.argv)
        rows = common.load_ledger(self.ledger)
        self.assertEqual([r["tokens"] for r in rows], [None, None])
        self.assertEqual((rows[0]["session_id"], rows[0]["outcome"]), ("thread", "timeout"))
        self.assertIsNone(run_metrics(rows)["usage"]["visible"]["tokens"])

    def test_invalid_scope(self):
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "prover",
                 "--run-id", "../invalid", expected=2)
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "prover",
                 "--event", "start", expected=2)
        self.record("prover", "--event-id", "call", "--at", "2026-01-01", expected=2)
        self.assertFalse((self.work / ".formalizer").exists())
