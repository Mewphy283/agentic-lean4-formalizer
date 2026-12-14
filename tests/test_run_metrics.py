"""Replay metadata-only runs without model or Lean calls."""
import json

from support import WorkspaceTest
from scripts._common import load_config
from scripts.coverage_audit import ledger_metrics, run_metrics


def stamp(seconds):
    return f"2026-01-01T00:00:{seconds:02d}Z"


def event(key, kind, **fields):
    return dict(run_id="sample", event_id=key, kind=kind, **fields)


def interval(key, kind, a, b, **fields):
    return event(key, kind, started_at=stamp(a), ended_at=stamp(b), elapsed_s=b-a, **fields)


class RunMetricsTests(WorkspaceTest):
    def test_requests_lower_bounds_and_replay(self):
        labels = dict(role="prover", model="m", reasoning_effort="high", cards=["a", "b"])
        call = interval("a", "call", 0, 2, outcome="timeout", usage_status="partial",
                        tokens=40, prompt_tokens=40, **labels)
        retry = interval("b", "call", 2, 3, retry_of="a", outcome="completed",
                         usage_status="known", tokens=50, prompt_tokens=44, cached_tokens=30,
                         completion_tokens=6, reasoning_tokens=0, server_model="reply", **labels)
        step = event("step", "result", outcome="solved", stage="fill", target="goal",
                     tokens=90, elapsed_s=3, **labels)
        host = event("h", "host", ts=stamp(1), step_index=1, session_id="session",
                     role="orchestrator", outcome="completed", usage_status="unknown", tokens=None)
        rows = [call, retry, step, host]
        report = ledger_metrics(rows, by_card=True)
        self.assertEqual(report, ledger_metrics(rows + rows, by_card=True))
        obs = report["observations"]
        self.assertEqual(obs, run_metrics(iter(rows)))
        self.assertEqual(obs["usage"]["visible"], dict(tokens=90, prompt_tokens=84,
                         completion_tokens=6, reasoning_tokens=0, cached_tokens=30))
        self.assertEqual(obs["usage"]["missing"]["tokens"], 1)
        self.assertEqual(obs["usage"]["missing"]["reasoning_tokens"], 2)
        unknown, known = obs["by_request"]
        self.assertEqual((unknown["model"], unknown["host_steps"]), ("unknown", 1))
        self.assertIsNone(unknown["visible"]["tokens"])
        self.assertEqual((known["role"], known["model"], known["reasoning_effort"]), ("prover", "m", "high"))
        self.assertEqual((known["calls"], known["retries"], known["shared"]), (2, 1, 2))
        self.assertEqual(known["status"], {"known": 1, "partial": 1})
        self.assertEqual(known["outcomes"], {"completed": 1, "timeout": 1})
        self.assertEqual((known["server_model_missing"], known["server_effort_missing"]), (1, 2))
        self.assertEqual(report["model_effort_summary"]["prover:m@high"]["runs"], 2)
        self.assertEqual(report["token_share"]["prover"]["count"], 90)
        self.assertEqual(report["sorry_closure_attribution"]["prover"]["count"], 2)
        self.assertEqual(report["by_card"]["a"]["prover_runs"], 2)
        self.assertEqual(report["by_card"]["b"]["total_elapsed_s"], 1.5)
        self.assertEqual(sum(c["total_tokens"] for c in report["by_card"].values()), 90)
        self.assertIsNone(obs["timing"]["wall_s"])

    def test_interval_union_and_timeout_diagnostic(self):
        start = event("start", "start", ts="2026-01-01T01:00:00+01:00")
        finish = event("end", "finish", ts=stamp(16))
        base = [start, interval("a", "call", 0, 10, outcome="timeout"),
                interval("b", "lean", 6, 14, outcome="completed"), finish]
        timing = run_metrics(base)["timing"]
        self.assertEqual((timing["sum_s"], timing["union_s"], timing["overlap_s"]), (18, 14, 4))
        self.assertEqual((timing["wall_s"], timing["unattributed_s"]), (16, 2))
        self.assertIsNone(timing["blocked_union_s"])
        overlap = [interval("c", "call", 8, 12, outcome="timeout"),
                   interval("d", "call", 12, 13, outcome="completed"),
                   interval("q", "queue", 1, 3, blocked=True),
                   interval("o", "other", 2, 4, blocked=True),
                   event("gap", "lean", elapsed_s=200)]
        timing = run_metrics(base + overlap)["timing"]
        self.assertEqual((timing["sum_s"], timing["union_s"], timing["overlap_s"]), (27, 14, 10))
        self.assertEqual(timing["blocked_union_s"], 3)
        self.assertEqual((timing["timeout_union_s"], timing["wall_excluding_timeouts_s"]), (12, 4))
        self.assertEqual(timing["completed_call_s"], 1)
        self.assertEqual(timing["by_kind"]["lean"]["union_s"], 8)
        self.assertEqual(timing["missing"], ["gap"])

    def test_human_and_decision_evidence(self):
        start = event("start", "start", ts=stamp(0))
        finish = event("end", "finish", ts=stamp(9), human_complete=True)
        self.assertEqual(run_metrics([start, finish])["human"]["count"], 0)
        human = event("h", "human", stage="clarification", evidence="question", ts=stamp(3))
        rows = [start, human, human, event("review", "review", target="a", outcome="partial",
                evidence="check", session_id="reader", prompt="discard"), event("decision", "decision", target="a",
                stage="simulation", evidence="test"), event("revision", "revision", version="v2",
                parent_id="review", target="b", evidence="patch"), dict(finish, human_complete=False)]
        report = run_metrics(rows)
        self.assertEqual(report["human"], dict(complete=False, visible=1, count=None,
                                              by_type={"clarification": 1}))
        self.assertEqual(report["evidence"]["review"]["outcome"], "partial")
        self.assertEqual(report["evidence"]["review"]["session_id"], "reader")
        self.assertEqual(report["evidence"]["revision"]["version"], "v2")
        self.assertEqual(report["evidence"]["revision"]["parent_id"], "review")
        self.assertNotIn("discard", json.dumps(report))
        self.assertEqual(run_metrics(rows[:-1] + [finish])["human"]["count"], 1)
        self.assertIsNone(run_metrics(rows[:-1])["human"]["count"])

    def test_resource_scope_and_non_calls(self):
        rows = [event("l", "lean", resource_scope="direct", user_time_ns=5, read_ops=0,
                      role="drafter", tokens=700, elapsed_s=1),
                event("l2", "lean", resource_scope="direct", user_time_ns=7),
                event("l3", "lean", resource_scope="unavailable", user_time_ns=None),
                event("mock", "call", role="drafter", stage="draft", outcome="completed",
                      model="m", usage_status="n/a", tokens=None),
                event("r", "result", role="drafter", stage="draft", outcome="passed",
                      rounds=1, tokens=10, elapsed_s=1)]
        report = ledger_metrics(rows)
        self.assertEqual(report["drafter_round_1_pass_rate"], 1)
        self.assertEqual(report["token_share"]["drafter"]["count"], 0)
        obs = report["observations"]
        self.assertEqual(obs["lean_resources"]["direct"], dict(commands=2, measured_processes=2,
                         visible=dict(user_time_ns=12, read_ops=0), samples=dict(user_time_ns=2, read_ops=1)))
        self.assertEqual(obs["lean_resources"]["unavailable"]["measured_processes"], 0)
        self.assertIsNone(obs["usage"]["visible"]["tokens"])
        self.assertEqual(obs["usage"]["missing"]["tokens"], 0)
        self.assertEqual(obs["usage"]["server_effort_missing"], 0)

    def test_conflicts_and_bad_clocks(self):
        a = interval("a", "call", 0, 1)
        for rows in ([a, dict(a, tokens=1)], [a, dict(a, run_id="other")],
                     [dict(a, event_id="")], [a, {}], [interval("b", "call", 2, 1)],
                     [dict(a, started_at=stamp(0)[:-1])], [a, event("end", "finish", ts=stamp(0))]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                run_metrics(rows)

    def test_cli_isolation_and_legacy_zeros(self):
        legacy = ledger_metrics([dict(role="prover", tokens=0),
                                 dict(role="prover", usage_status="known", tokens=0),
                                 dict(role="human", tokens=1000)])
        self.assertNotIn("observations", legacy)
        self.assertEqual(legacy["missing"]["usage"]["tokens"], 1)
        self.assertEqual(legacy["token_share"]["human"]["count"], 0)
        path = load_config(None, self.work, "sample").ledger_path
        path.parent.mkdir(parents=True)
        rows = [event("start", "start", ts=stamp(0)), event("end", "finish", ts=stamp(9))]
        data = "".join(json.dumps(row) + "\n" for row in rows)
        path.write_text(data, encoding="utf-8")
        args = ["coverage_audit", "--root", self.work, "--ledger", "--run-id", "sample", "--json"]
        self.assertEqual(json.loads(self.cli(*args).stdout)["observations"], run_metrics(rows))
        self.cli(*args, "--since", "2026-01-01", expected=2)
        self.cli(*args, "--ledger-path", path, expected=2)
        for bad in (data + "{\n", data.replace("sample", "other"), ""):
            path.write_text(bad, encoding="utf-8")
            self.cli(*args, expected=2)
