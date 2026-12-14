"""Offline CLI dispatch tests. Capture the argv and the actual serialized ledger."""
import io
import json
import subprocess
import sys
from unittest.mock import patch

from support import WorkspaceTest
from scripts import _common as common
from scripts import lean_worker, run_role


class CliEffortTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.cfg = common.load_config(root_override=self.work)
        self.prompt = self.work / "input.md"
        self.prompt.write_text("Prove True.", encoding="utf-8")
        self.result = self.work / "result.md"

    def invoke(self, app, args, *, role=None, response="trivial", status=0, rejected=False):
        if app is lean_worker:
            role = role or "drafter"
            cli = ["worker", "--role", role, "--mode", "draft", "--max-fix-rounds", "0",
                   "--spec", str(self.prompt), "--file", str(self.work / "Demo.lean")]
        else:
            role = role or "prover"
            cli = ["runner", "--role", role, "--input", str(self.prompt), "--out", str(self.result)]
        with (patch.object(sys, "argv", cli + args), patch.object(app, "utf8_stdout"),
              patch.object(app, "load_config", return_value=self.cfg),
              patch.object(common, "load_env_vars", return_value={}),
              patch.object(lean_worker, "load_env_vars", return_value={}),
              patch.object(lean_worker, "find_lake", return_value="lake"),
              patch.object(lean_worker, "local_check", return_value=(True, "", "")),
              patch.object(sys, "stdout", io.StringIO()), patch.object(sys, "stderr", io.StringIO()) as err,
              patch.object(common.subprocess, "run", return_value=subprocess.CompletedProcess(
                  [], status, response, "")) as run):
            if rejected:
                with self.assertRaises(SystemExit) as rejected_call:
                    app.main()
                self.assertEqual(rejected_call.exception.code, 2)
                self.assertIn("effort", err.getvalue())
                run.assert_not_called()
                return
            self.assertEqual(app.main(), int(status != 0))
            run.assert_called_once()
            self.assertIs(run.call_args.kwargs["shell"], False)
            return run.call_args.args[0]

    def test_overrides_match_dispatched_command_and_ledger(self):
        for app, role in [(lean_worker, self.cfg.roles.drafter), (run_role, self.cfg.roles.prover)]:
            role.backend = "cli"
            role.params = {"reasoning_effort": "low"}
            for original, expected in [
                (["-c", 'model_reasoning_effort="xhigh"'], ["-c", 'model_reasoning_effort="ultra"']),
                (["--config", "reasoning_effort = 'high'"], ["--config", "reasoning_effort = 'ultra'"]),
                (["--config=model_reasoning_effort=low"], ["--config=model_reasoning_effort=ultra"]),
                (["--effort", "high"], ["--effort", "ultra"]),
                (["--reasoning-effort", "high"], ["--reasoning-effort", "ultra"]),
                (["--effort=high"], ["--effort=ultra"]),
                (["--reasoning-effort=high"], ["--reasoning-effort=ultra"]),
            ]:
                with self.subTest(app=app.__name__, original=original):
                    prefix = ["tool", "--model", "{model}", "-c", "other=high"]
                    role.argv = prefix + original + ["-"]
                    command = self.invoke(app, ["--model", "demo", "--effort", "ultra"])
                    self.assertEqual(command, ["tool", "--model", "demo", "-c", "other=high", *expected, "-"])
                    self.assertEqual(role.argv, prefix + original + ["-"])
                    row = common.load_ledger(self.cfg.ledger_path)[-1]
                    self.assertEqual((row["backend"], row["model"], row["reasoning_effort"]), ("cli", "demo", "ultra"))

    def test_cli_defaults_ignore_api_params_and_stop_at_delimiter(self):
        role = self.cfg.roles.drafter
        role.params = {"reasoning_effort": "low"}
        for args, expected in [(["--effort=xhigh"], "xhigh"), (["--", "--effort=low"], None)]:
            role.argv = ["tool", *args]
            self.assertEqual(self.invoke(lean_worker, ["--backend", "cli"]), role.argv)
            self.assertEqual(common.load_ledger(self.cfg.ledger_path)[-1]["reasoning_effort"], expected)

    def test_rejects_missing_ambiguous_or_malformed_slots_before_dispatch(self):
        for app, role in [(run_role, self.cfg.roles.prover), (lean_worker, self.cfg.roles.drafter)]:
            role.backend = "cli"
            for args in [[], ["--", "--effort=high"], ["--effort"], ["--effort="],
                         ["--reasoning-effort", "--other"], ["-c", 'model_reasoning_effort="bad'],
                         ["--effort=high", "-c", "model_reasoning_effort=low"]]:
                with self.subTest(app=app.__name__, args=args):
                    role.argv = ["tool", *args]
                    self.invoke(app, ["--effort", "ultra"], rejected=True)
            role.argv = ["tool", "-c", 'model_reasoning_effort="high"']
            for invalid in ["", "--read-only", "two words", "bad\nvalue", "{model}", 'a",other="b']:
                with self.subTest(app=app.__name__, invalid=invalid):
                    self.invoke(app, ["--effort=" + invalid], rejected=True)
        self.assertFalse(self.cfg.ledger_path.exists())
        self.assertFalse(self.result.exists())

    def test_auditor_and_failed_candidate_keep_the_requested_value(self):
        auditor = self.cfg.roles.auditor
        auditor.argv = ["tool", "--read-only", "--effort=high", "-"]
        verdict = "json\n" + json.dumps({"verdict": "PASS", "findings": []}) + "\n"
        command = self.invoke(run_role, ["--reasoning-effort=ultra"], role="auditor",
                              response=run_role.FENCE + verdict + run_role.FENCE)
        self.assertEqual(command, ["tool", "--read-only", "--effort=ultra", "-"])
        self.cfg.roles.prover.argv = ["tool", "--effort", "low", "{prompt_file}"]
        command = self.invoke(run_role, ["--effort", "high"], status=3)
        self.assertEqual(command[:3], ["tool", "--effort", "high"])
        self.assertFalse(list(self.cfg.ledger_path.parent.glob("*.md")))
        self.cfg.roles.drafter.argv = ["tool", "--effort", "medium"]
        command = self.invoke(lean_worker, ["--backend", "cli", "--effort", "low"], status=3)
        self.assertEqual(command, ["tool", "--effort", "low"])
        rows = common.load_ledger(self.cfg.ledger_path)
        self.assertEqual([(r["outcome"], r["reasoning_effort"]) for r in rows],
                         [("PASS", "ultra"), ("error", "high"), ("failed", "low")])

    def test_api_override_does_not_require_or_rewrite_cli_argv(self):
        for app, role in [(run_role, "prover"), (lean_worker, "drafter")]:
            with self.subTest(app=app.__name__):
                selected = getattr(self.cfg.roles, role)
                selected.argv = ["tool", "--effort=low"]
                selected.params = {"reasoning_effort": "low", "stream": False}
                env = {selected.base_url_env: "https://example.invalid"}
                args = ["runner", "--role", role, "--backend", "api", "--effort", "high"]
                if app is lean_worker:
                    args.extend(["--mode", "draft", "--spec", str(self.prompt), "--file", str(self.result)])
                else:
                    args.extend(["--input", str(self.prompt), "--out", str(self.result)])
                reply = io.BytesIO(b'{"choices":[{"message":{"content":"trivial"}}]}')
                with (patch.object(sys, "argv", args), patch.object(app, "utf8_stdout"),
                      patch.object(sys, "stdout", io.StringIO()),
                      patch.object(app, "load_config", return_value=self.cfg),
                      patch.object(common, "load_env_vars", return_value=env),
                      patch.object(lean_worker, "load_env_vars", return_value=env),
                      patch.object(lean_worker, "find_lake", return_value="lake"),
                      patch.object(lean_worker, "local_check", return_value=(True, "", "")),
                      patch.object(common.urllib.request, "urlopen", return_value=reply) as post,
                      patch.object(common.subprocess, "run") as run):
                    self.assertEqual(app.main(), 0)
                    run.assert_not_called()
                    self.assertEqual(json.loads(post.call_args.args[0].data)["reasoning_effort"], "high")
                self.assertEqual(selected.argv, ["tool", "--effort=low"])
                self.assertEqual(common.load_ledger(self.cfg.ledger_path)[-1]["reasoning_effort"], "high")

    def test_record_only_does_not_require_a_cli_slot(self):
        args = ["runner", "--record-only", "--role", "prover", "--backend", "cli", "--effort", "custom"]
        with (patch.object(sys, "argv", args), patch.object(run_role, "utf8_stdout"),
              patch.object(run_role, "load_config", return_value=self.cfg),
              patch.object(common.subprocess, "run") as run):
            self.assertEqual(run_role.main(), 0)
            run.assert_not_called()
        self.assertEqual(common.load_ledger(self.cfg.ledger_path)[0]["reasoning_effort"], "custom")
