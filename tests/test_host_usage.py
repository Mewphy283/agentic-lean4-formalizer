"""Synthetic host transcripts. No host installation or account is required."""
from hashlib import sha256
import json

from support import WorkspaceTest
from scripts._host_usage import host_entries


def stamp(n):
    return f"2026-01-01T00:00:{n:02d}Z"


def user(step):
    return dict(type="USER_INPUT", step_index=step, content="private input")


def response(step):
    return dict(type="PLANNER_RESPONSE", step_index=step, model="example-high",
                created_at=stamp(step), input_tokens=10, cache_read_tokens=30,
                output_tokens=4, reasoning_tokens=3, content="private response")


def context(name, effort=None):
    return dict(type="turn_context", payload=dict(model=name, effort=effort))


def receipt(n, end, last=None):
    info = {}
    if end is not None:
        info["total_token_usage"] = end if isinstance(end, dict) else dict(total_tokens=end)
    if last is not None:
        info["last_token_usage"] = last if isinstance(last, dict) else dict(total_tokens=last)
    return dict(timestamp=stamp(n), type="event_msg", payload=dict(type="token_count", info=info))


class HostUsageTests(WorkspaceTest):
    def parse(self, rows, **kwargs):
        path = self.work / "log.jsonl"
        path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
        return host_entries(path, session_id="session-a", **kwargs)

    def test_user_turn_tail_replay_and_overlap(self):
        start = [user(1), response(2), user(4), response(5)]
        progress = {}
        fmt, initial = self.parse(start, user_step=4, progress=progress)
        self.assertFalse(progress["closed_by_next_user"])
        self.assertEqual(fmt, "antigravity")
        self.assertEqual([r["step_index"] for r in initial], [5])
        more = start + [dict(response(6), model="next-xhigh"), user(7), response(8)]
        _, rows = self.parse(more, user_step=4, progress=progress)
        self.assertTrue(progress["closed_by_next_user"])
        self.assertEqual(rows[:1], initial)
        self.assertEqual(self.parse(more, since=stamp(4), until=stamp(6))[1], rows)
        self.assertEqual([r["step_index"] for r in rows], [5, 6])
        self.assertEqual([r["reasoning_effort"] for r in rows], ["high", "xhigh"])
        self.assertEqual(len({r["event_id"] for r in initial + rows}), 2)
        self.assertEqual(rows[0]["source_sha256"], sha256(json.dumps(start[3]).encode()).hexdigest())
        self.assertEqual((rows[0]["tokens"], rows[0]["prompt_tokens"], rows[0]["reasoning_tokens"]),
                         (44, 40, 3))
        self.assertNotIn("private", json.dumps(rows))
        self.assertNotIn(str(self.work), json.dumps(rows))

    def test_unknown_partial_zero_and_bad_metadata(self):
        _, rows = self.parse([user(0), dict(type="PLANNER_RESPONSE", step_index=1, model="private text"),
                              dict(response(2), input_tokens=True, cache_read_tokens=-1, reasoning_tokens=None),
                              dict(response(3), input_tokens=0, cache_read_tokens=0, output_tokens=0,
                                   reasoning_tokens=0)], user_step=0)
        self.assertEqual([(r["tokens"], r["usage_status"]) for r in rows],
                         [(None, "unknown"), (4, "partial"), (0, "known")])
        self.assertIsNone(rows[0]["ts"])
        self.assertIsNone(rows[0]["model"])
        self.assertIsNone(rows[1]["cached_tokens"])
        self.assertIsNone(rows[1]["reasoning_tokens"])

    def test_invalid_scope_and_mixed_sessions(self):
        for rows, kwargs in [
            ([user(1), response(2)], dict(user_step=2)),
            ([user(1), response(2)], dict(user_step=1, since=stamp(1))),
            ([context("a")], dict(user_step=0)),
            ([response(2)], dict(since="2026-01-01")),
            ([response(2)], dict(since=stamp(2), until=stamp(1))),
            ([response(2), context("b")], {}),
            ([dict(response(2), session_id="session-b")], {}),
            ([dict(type="session_meta", payload=dict(id="session-b")), receipt(2, 10)], {}),
            ([dict(receipt(2, 10), thread_id="session-b")], {}),
            ([response(2), dict(response(2), output_tokens=400)], {}),
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.parse(rows, **kwargs)
        with self.assertRaises(ValueError):
            host_entries(self.work / "log.jsonl", session_id="")

    def test_claude_streaming_dedupe_and_time_zones(self):
        def message(n, count):
            usage = dict(input_tokens=10, cache_read_input_tokens=100,
                         cache_creation_input_tokens=20, output_tokens=count)
            return dict(type="assistant", sessionId="session-a", timestamp=stamp(n),
                        message=dict(id="private id", model="example", usage=usage))
        fmt, rows = self.parse([message(1, 5), message(2, 30), message(3, 9)])
        self.assertEqual(fmt, "claude-code")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tokens"], 160)
        self.assertEqual(rows[0]["cached_tokens"], 100)
        self.assertIsNone(rows[0]["reasoning_tokens"])
        self.assertNotIn("private", json.dumps(rows))
        _, filtered = self.parse([message(1, 5), message(2, 30)],
                                 since="2026-01-01T08:00:02+08:00", inclusive_since=True)
        self.assertEqual(filtered, rows)

    def test_codex_baseline_duplicate_reset_and_new_generation(self):
        log = [context("alpha", "high"), receipt(1, 100), receipt(2, 160),
               receipt(3, 160), receipt(4, 210), receipt(5, 25, 10), receipt(6, 40)]
        fmt, rows = self.parse(log, since=stamp(1))
        self.assertEqual(fmt, "codex")
        self.assertEqual([r["tokens"] for r in rows], [60, 50, 10, 15])
        self.assertEqual((rows[0]["counter_start"], rows[0]["counter_end"]), (100, 160))
        self.assertEqual(rows[2]["usage_note"], "counter_reset")
        self.assertEqual(rows[2]["usage_status"], "partial")
        self.assertEqual([r["generation"] for r in rows], [0, 0, 1, 1])
        self.assertEqual(rows[1:], self.parse(log, since=stamp(2))[1])
        self.assertEqual(rows, self.parse(log)[1][1:])

    def test_codex_missing_baseline_reset_and_receipt(self):
        _, rows = self.parse([receipt(1, 100), receipt(2, 160), receipt(3, 30),
                              receipt(4, None), receipt(5, 210, 10)])
        self.assertEqual([r["tokens"] for r in rows], [None, 60, None, None, 10])
        self.assertEqual([r["usage_status"] for r in rows],
                         ["unknown", "known", "unknown", "unknown", "partial"])
        self.assertEqual(rows[-1]["counter_end"], 210)

    def test_codex_model_change_requires_matching_per_call_receipt(self):
        last = dict(input_tokens=40, output_tokens=10, cached_input_tokens=20,
                    reasoning_output_tokens=3, total_tokens=50)
        _, rows = self.parse([context("alpha", "high"), receipt(1, 100, 100),
                              context("beta"), receipt(2, 150, last),
                              context("gamma", "low"), receipt(3, 210, 30)])
        self.assertEqual([r["tokens"] for r in rows], [100, 50, 60])
        self.assertEqual([r["model"] for r in rows], ["alpha", "beta", None])
        self.assertEqual([r["reasoning_effort"] for r in rows], ["high", None, None])
        self.assertEqual((rows[1]["cached_tokens"], rows[1]["reasoning_tokens"]), (20, 3))
        self.assertEqual(rows[2]["usage_note"], "unattributed_change")

    def test_codex_inclusive_counter_components(self):
        a = dict(input_tokens=10, output_tokens=5, cached_input_tokens=8, reasoning_output_tokens=1)
        b = dict(input_tokens=40, output_tokens=15, cached_input_tokens=25, reasoning_output_tokens=7)
        _, rows = self.parse([receipt(1, a, a), receipt(2, b), receipt(3, b)])
        self.assertEqual([r["tokens"] for r in rows], [15, 40])
        self.assertEqual([rows[1][k] for k in ("prompt_tokens", "completion_tokens",
                                              "cached_tokens", "reasoning_tokens")], [30, 10, 17, 6])

    def test_codex_repeated_snapshots_and_empty_receipts_after_switch(self):
        _, rows = self.parse([context("alpha"), receipt(1, 100, 100), context("beta"),
                              receipt(2, None), receipt(3, 100, 100), receipt(4, 150),
                              receipt(1, 100, 100), receipt(5, 155)])
        self.assertEqual([r["tokens"] for r in rows], [100, None, 50, 5])
        self.assertIsNone(rows[2]["model"])
        self.assertEqual(rows[2]["usage_note"], "unattributed_change")
        self.assertEqual(rows[3]["model"], "beta")

    def test_codex_stale_last_or_mixed_turn_and_counter(self):
        _, rows = self.parse([receipt(1, 100, 120), receipt(2, 20, 120)])
        self.assertEqual([r["tokens"] for r in rows], [None, None])
        turn = dict(type="turn.completed", usage=dict(input_tokens=10, output_tokens=2))
        self.assertEqual(self.parse([turn])[1][0]["tokens"], 12)
        with self.assertRaises(ValueError):
            self.parse([receipt(1, 12, 12), turn])
        with self.assertRaises(ValueError):
            self.parse([dict(type="thread.started", thread_id="session-b"), turn])
