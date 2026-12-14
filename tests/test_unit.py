"""Fast unit regressions for card parsing, evidence and workflow policy."""
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from support import ROOT, MINI, AUDIT, WorkspaceTest
from scripts import _common as common
from scripts import lean_worker, verify
from scripts.audit_bundle import source_evidence
from scripts.check_cards import check
from scripts.coverage_audit import ledger_metrics, report
from scripts.lean_worker import check_forbidden, find_sorry_targets, splice_sorry, tactics_from
from scripts.run_role import canary_detected, parse_verdict
from scripts.mock_llm_server import MockLLMServer, mock_response, usage_for


class ConfigAndCardsTests(WorkspaceTest):
    def test_config_discovery_override_defaults_and_params(self):
        config = self.work / "formalizer.toml"
        config.write_text('[paths]\ncards="documents"\nmath="facts"\ntargets=["claims", "notes"]\n'
                          '[roles.drafter]\nbackend="mock"\nparams={ stream=false }\n',
                          encoding="utf-8")
        nested = self.work / "nested"
        nested.mkdir()
        with patch("pathlib.Path.cwd", return_value=nested):
            cfg = common.load_config()
        self.assertEqual(cfg.config_path, config)
        self.assertEqual(cfg.cards_dir, self.work / "documents")
        self.assertEqual(cfg.math_dir, self.work / "documents" / "facts")
        self.assertEqual(cfg.target_dirs, [cfg.cards_dir / "claims", cfg.cards_dir / "notes"])
        self.assertEqual(cfg.roles.drafter.params, {"stream": False})
        self.assertEqual(cfg.lean.allowed_axioms, ["propext", "Classical.choice", "Quot.sound"])
        override = common.load_config(config, nested)
        self.assertEqual(override.math_dir, nested / "documents" / "facts")
        with self.assertRaises(FileNotFoundError):
            common.load_config(self.work / "missing.toml")
        self.assertEqual(common.load_config(MINI / "formalizer.toml").lean_lib, "Blueprint")

    def test_dynamic_links_bom_crlf_and_frontmatter(self):
        root = self.work
        cfg = common.load_config(root_override=root)
        path = cfg.math_dir / "sub" / "test.md"
        path.parent.mkdir(parents=True)
        dep = cfg.math_dir / "other card.md"
        dep.write_text("---\nkind: setting\n---\n", encoding="utf-8")
        module = cfg.lean_lib_dir / "Nested.lean"
        module.parent.mkdir(parents=True)
        module.write_text("theorem demo : True := trivial\n", encoding="utf-8")
        card = """---
kind: "theorem"
status: ready # inline comment
tags:
  - arithmetic
  - example
---
# Card title
## Assumptions
See [dependency](../other%20card.md#part) and [reference][ref].
[ref]: ../other%20card.md
External [site](https://example.org/card.md) and [anchor](#statement).
## Statement
Statement body.
## Proof
Proof body.
## Lean
Coverage: full.
- [`demo`](../../../lean/Blueprint/Nested.lean)
- [demo](../../../lean/Blueprint/Nested.lean#L1)
"""
        path.write_bytes(card.replace("\n", "\r\n").encode("utf-8-sig"))
        parsed = common.parse_card(path, cfg)
        self.assertEqual(parsed["kind"], "theorem")
        self.assertEqual(parsed["status"], "ready")
        self.assertEqual(parsed["title"], "Card title")
        self.assertEqual(parsed["statement"], "Statement body.")
        self.assertEqual(parsed["proof"], "Proof body.")
        self.assertEqual(parsed["coverage"], "full")
        self.assertEqual(parsed["math_deps"], ["other card"])
        self.assertEqual(parsed["decls"], [("demo", "Blueprint/Nested.lean")])
        self.assertEqual(common.parse_frontmatter(common.read_text(path))["tags"], ["arithmetic", "example"])
        self.assertFalse(check(cfg))
        self.assertEqual(common.resolve_card(cfg, "test"), path)
        self.assertIsNone(common.local_link("https://example.org/x", path.parent))
        self.assertIsNone(common.local_link("#section", path.parent))

    def test_bad_frontmatter_duplicate_ids_and_broken_links(self):
        for malformed in ("missing", "---\nkind: setting", "---\nkind: theorem\nkind: setting\n---",
                          '---\nkind: "unterminated\n---', "---\nkind: [bad\n---"):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                common.parse_frontmatter(malformed)
        cfg = common.load_config(root_override=self.work)
        for folder in [cfg.math_dir, cfg.math_dir / "sub"]:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "bad.md").write_text("---\nkind: theorem\n---\n[broken](missing.md)\n"
                                           "## Lean\nCoverage: unknown.\n", encoding="utf-8")
        problems = "\n".join(check(cfg))
        for expected in ("duplicate card ID", "invalid internal link", "missing Assumptions", "invalid Lean coverage"):
            self.assertIn(expected, problems)
        with self.assertRaises(ValueError):
            common.resolve_card(cfg, "bad")


    def test_prose_module_links_do_not_count_as_declarations(self):
        (self.work / "formalizer.toml").write_text('[paths]\nlean_lib="Lib"\n', encoding="utf-8")
        cfg = common.load_config(root_override=self.work)
        cfg.math_dir.mkdir(parents=True)
        cfg.lean_lib_dir.mkdir(parents=True)
        module = cfg.lean_lib_dir / "Mod.lean"
        module.write_text("theorem demo : True := trivial\n", encoding="utf-8")
        (cfg.lean_dir / "Outside.lean").touch()
        card = cfg.math_dir / "example.md"
        header = "---\nkind: setting\n---\n## Lean\nCoverage: setting.\n"
        destination = "../../lean/Lib/Mod.lean"
        decl = f"[demo]({destination})\n"
        prose = f"[Lib/Mod.lean]({destination}) and [`Mod.lean`]({destination}#L1)\n"
        card.write_text(header + decl + prose, encoding="utf-8")
        self.assertEqual(check(cfg), [])
        self.assertEqual(common.parse_card(card, cfg)["decls"], [("demo", "Lib/Mod.lean")])
        card.write_text(header + prose, encoding="utf-8")
        problems = check(cfg)
        self.assertEqual(len(problems), 1)
        self.assertIn("missing valid Lean declaration link", problems[0])
        for link in (f"[Lib/Mod]({destination})", "[Missing.lean](../../lean/Lib/Missing.lean)",
                     "[Outside.lean](../../lean/Outside.lean)"):
            with self.subTest(link=link):
                card.write_text(header + decl + link, encoding="utf-8")
                self.assertIn("invalid Lean declaration link", "\n".join(check(cfg)))


class VerifyTimeoutTests(WorkspaceTest):
    def test_probe_timeout_precedence_and_timeout_error(self):
        (self.work / "cards/math").mkdir(parents=True)
        config = self.work / "formalizer.toml"
        built = subprocess.CompletedProcess([], 0, "", "")
        with (patch.object(verify, "find_lake", return_value="lake"),
              patch.object(verify.subprocess, "run", return_value=built) as build,
              patch.object(verify, "run_lean", return_value=built) as probe,
              patch.object(verify, "utf8_stdout"), patch("sys.stdout", new_callable=io.StringIO) as output):
            for setting, cli, expected in ((None, [], 600), (900, [], 900),
                                           (900, ["--timeout", "7"], 7), (0, [], None),
                                           (900, ["--timeout", "0"], None)):
                with self.subTest(setting=setting, cli=cli):
                    if setting is not None:
                        config.write_text(f"[lean]\nverify_timeout={setting}\n", encoding="utf-8")
                    with patch.object(sys, "argv", ["verify", "--root", str(self.work), *cli]):
                        self.assertEqual(verify.main(), 0)
                    self.assertEqual(probe.call_args.kwargs["timeout"], expected)
                    self.assertNotIn("timeout", build.call_args.kwargs)
            probe.side_effect = subprocess.TimeoutExpired("lean", 1)
            with patch.object(sys, "argv", ["verify", "--root", str(self.work), "--timeout", "1"]):
                self.assertEqual(verify.main(), 1)
            self.assertIn("timed out", output.getvalue())
            self.assertIn("--timeout", output.getvalue())
            self.assertIn("lean.verify_timeout", output.getvalue())

    def test_run_lean_timeout_forwarding(self):
        with patch.object(common.subprocess, "run") as run:
            for args, expected in (((), 120), ((3,), 3), ((0,), None), ((-1,), None), ((None,), None)):
                common.run_lean("lake", self.work, "", *args)
                self.assertEqual(run.call_args.kwargs["timeout"], expected)


class CoverageTests(WorkspaceTest):
    def test_target_math_closure_ignores_cross_links(self):
        cfg = common.load_config(root_override=self.work)
        cfg.math_dir.mkdir(parents=True)
        targets = cfg.target_dirs[0]
        targets.mkdir(parents=True)
        (cfg.math_dir / "M1.md").write_text(
            "[B](../claims/B.md)\n## Lean\nCoverage: full.\n", encoding="utf-8")
        (cfg.math_dir / "M2.md").write_text(
            "## Lean\nCoverage: partial.\n", encoding="utf-8")
        (targets / "A.md").write_text(
            "[M1](../math/M1.md) and [B](B.md)\n", encoding="utf-8")
        (targets / "B.md").write_text(
            "[M2](../math/M2.md)\n", encoding="utf-8")
        details = report(cfg)["targets"][str(targets.relative_to(cfg.root_dir))]["details"]
        rows = {row["target"]: row for row in details}
        self.assertEqual(rows["A"], {"target": "A", "math_closure": 1, "complete": True,
                                     "near": False, "remaining_core": 0, "remaining_total": 0})
        self.assertEqual(rows["B"], {"target": "B", "math_closure": 1, "complete": False,
                                     "near": True, "remaining_core": 1, "remaining_total": 1})

    def test_transitive_math_closure_near_and_unique_declarations(self):
        cfg = common.load_config(root_override=self.work)
        cfg.math_dir.mkdir(parents=True)
        targets = cfg.target_dirs[0]
        targets.mkdir(parents=True)
        (cfg.math_dir / "M1.md").write_text(
            "[M2](M2.md) and [M3](M3.md)\n## Lean\nCoverage: full.\n"
            "- [`demo`](../../lean/Blueprint/One.lean)\n", encoding="utf-8")
        (cfg.math_dir / "M2.md").write_text(
            "## Lean\n- [`demo`](../../lean/Blueprint/Two.lean)\n"
            "- [`demo`](../../lean/Blueprint/One.lean)\n", encoding="utf-8")
        (cfg.math_dir / "M3.md").write_text(
            "---\nformalize: deferred\n---\n## Lean\nCoverage: partial.\n", encoding="utf-8")
        (targets / "A.md").write_text("[M1](../math/M1.md)\n", encoding="utf-8")
        result = report(cfg)
        self.assertEqual(result["unique_linked_declarations"], 2)
        details = result["targets"][str(targets.relative_to(cfg.root_dir))]["details"]
        self.assertEqual(details, [{"target": "A", "math_closure": 3, "complete": False,
                                    "near": True, "remaining_core": 1, "remaining_total": 2}])


class EvidenceAndPolicyTests(WorkspaceTest):
    def test_proof_free_evidence_context_and_truncation(self):
        module = self.work / "Evidence.lean"
        module.write_text("""namespace Example
open Nat
section
variable (n : Nat)
local notation "N" => Nat
structure Many where
  a : N
  b : N
  c : N
theorem example (m : N) : m = m := by
  exact Eq.refl m
end
end Example
""", encoding="utf-8")
        evidence = source_evidence(module, {"Example.example"}, 2)
        for item in ("variable (n : Nat)", "local notation", "open Nat", "structure Many",
                     "[TRUNCATED 2 lines]", "theorem example (m : N) : m = m"):
            self.assertIn(item, evidence)
        self.assertNotIn("exact Eq.refl", evidence)
        self.assertNotIn(":= by", evidence)
        self.assertLess(evidence.index("namespace Example"), evidence.index("theorem example"))
        self.assertLess(evidence.index("theorem example"), evidence.index("end Example"))
        self.assertIn("-- Signatures not found: nonexistent", source_evidence(module, {"nonexistent"}, 32))
        self.assertNotIn("structure Many", source_evidence(module, {"Example.example"}, 32, linked=False))

    def test_forbidden_scanner_nested_comments_and_execution_keywords(self):
        policy = common.DEFAULTS["policy"]["forbidden"]
        code = """-- sorry #eval
/- unsafe /- run_cmd -/ admit -/
theorem sorryFree : True := trivial
def message := "not a comment /-"
"""
        masked = common.strip_lean_comments(code)
        self.assertEqual(len(masked), len(code))
        self.assertEqual(masked.count("\n"), code.count("\n"))
        self.assertFalse(check_forbidden(code, policy))
        raw = 'sorry admit axiom #eval run_cmd IO.Process unsafe implemented_by extern initialize debug.skipKernelTC sorryAx'
        self.assertEqual(set(check_forbidden(raw, policy)), set(policy) | {"sorryAx"})
        self.assertEqual(check_forbidden("sorry sorryAx", policy, allow_sorry=True), ["sorryAx"])
        self.assertEqual(check_forbidden("run_cmdFoo #evaluate unsafeName", policy), [])
        self.assertIn("initialize", check_forbidden("/- nested /- comment -/ end -/ initialize", policy))

    def test_placeholder_splicing(self):
        text = "-- sorry\ntheorem a : True := by sorry\ntheorem b : True := by\n  sorry\n"
        targets = find_sorry_targets(text)
        self.assertEqual([t[1] for t in targets], ["a", "b"])
        self.assertIn("theorem a : True := by\n  trivial", splice_sorry(text, targets[0], "trivial"))
        self.assertIn("theorem b : True := by\n  trivial", splice_sorry(text, targets[1], "trivial"))
        self.assertEqual(tactics_from("```lean\nby\n  omega\n```"), "omega")
        indented_cases = "  cases h with\n  | inl a =>\n    exact a\n  | inr b =>\n    exact b"
        expected_cases = "cases h with\n| inl a =>\n  exact a\n| inr b =>\n  exact b"
        self.assertEqual(tactics_from(indented_cases), expected_cases)
        self.assertEqual(tactics_from(f"\n  \n```lean4\r\n\n{indented_cases}\n   \r\n  ```\n"), expected_cases)
        self.assertEqual(tactics_from(f"  by  \n{indented_cases}\n"), expected_cases)
        self.assertEqual(tactics_from("  by intro h\n     exact h\n"), "intro h\nexact h")
        self.assertEqual(tactics_from("by apply id\n     h"), "apply id\n  h")
        self.assertEqual(tactics_from("  by  "), "")

    def test_auditor_independence_and_statement_change(self):
        cfg = common.load_config(MINI / "formalizer.toml")
        self.assertEqual(common.check_auditor_independence(cfg), "independent")
        cfg.roles.auditor.model = "mock-prover"
        with self.assertRaises(common.IndependenceError):
            common.check_auditor_independence(cfg)
        self.assertEqual(common.check_auditor_independence(cfg, True), "degraded")
        response = 'Analysis\n```json\n' + json.dumps({
            "verdict": "PASS", "findings": [{"card": "x", "verdict": "MINOR",
                "defect": "quantifier swap", "changes_statement": True}]}) + '\n```'
        verdict, normalized = parse_verdict(response)
        self.assertEqual(verdict["verdict"], "needs-human")
        self.assertEqual(verdict["findings"][0]["verdict"], "needs-human")
        self.assertIn("needs-human", normalized)
        self.assertTrue(canary_detected(verdict, {"card": "x", "expected_defect": ["quantifier", "SWAP"]}))
        self.assertFalse(canary_detected(verdict, {"card": "x", "expected_defect": "vacuity"}))
        self.assertFalse(canary_detected(verdict, {"card": "y", "expected_defect": "quantifier"}))
        with self.assertRaises(ValueError):
            parse_verdict("no verdict")


class MockAndLedgerTests(WorkspaceTest):
    def test_usage_fields_and_ledger_value_types(self):
        usage = dict(total_tokens=12, prompt_tokens=8, completion_tokens=4,
                     prompt_tokens_details={"cached_tokens": 3},
                     completion_tokens_details={"reasoning_tokens": 2})
        counts = dict(tokens=12, prompt_tokens=8, completion_tokens=4, cached_tokens=3, reasoning_tokens=2)
        self.assertEqual(common.usage_fields(usage), counts)
        self.assertEqual(common.usage_fields(dict(usage, cached_tokens=0, reasoning_tokens=1)),
                         dict(counts, cached_tokens=0, reasoning_tokens=1))
        for malformed in (None, [], {"total_tokens": "12", "prompt_tokens": True, "completion_tokens": 4.5,
                                     "prompt_tokens_details": [], "completion_tokens_details": None}):
            self.assertEqual(common.usage_fields(malformed), dict.fromkeys(counts, 0))
        path = self.work / "ledger.jsonl"
        common.append_ledger_entry(path, dict(counts, cards=["a", "b"], model=["m"], code="raw"))
        for bad in (["a", " "], ["a", 42], {"nested": "data"}):
            common.append_ledger_entry(path, dict(cards=bad))
        first, *others = common.load_ledger(path)
        first.pop("ts")
        self.assertEqual(first, dict(counts, cards=["a", "b"]))
        self.assertTrue(all(set(row) == {"ts"} for row in others))

    def test_record_only_and_batch_reporting(self):
        cfg = common.load_config(root_override=self.work)
        base = ("--record-only", "--root", self.work)
        out = self.cli("run_role", *base, "--role", "orchestrator", "--cards", "a")
        self.assertIn("Recorded", out.stdout)
        self.cli("run_role", *base, "--role", "prover", "--card", "a", "--model", "z",
                 "--effort", "xhigh", "--backend", "mcp", "--target", "demo", "--module", "Lib/Mod.lean",
                 "--stage", "escalation", "--outcome", "candidate", "--rounds", "2",
                 "--tokens", "13", "--prompt-tokens", "8", "--completion-tokens", "5",
                 "--cached-tokens", "4", "--reasoning-tokens", "3", "--elapsed-s", "2.5")
        self.cli("run_role", *base, "--role", "auditor", "--cards", "a, b", "--cards", "b,a",
                 "--stage", "audit", "--outcome", "MINOR", "--model", "reader", "--effort", "ultra",
                 "--tokens", "7", "--elapsed-s", "3", "--prompt-tokens", "4", "--completion-tokens", "3",
                 "--independence", "independent")
        orchestrator, prover, auditor = common.load_ledger(cfg.ledger_path)
        self.assertEqual((orchestrator["card"], orchestrator["cards"]), ("a", ["a"]))
        self.assertEqual((orchestrator["backend"], orchestrator["rounds"], orchestrator["tokens"],
                          orchestrator["elapsed_s"]), ("external", 1, 0, 0.0))
        self.assertEqual((prover["backend"], prover["target"], prover["module"], prover["reasoning_effort"]),
                         ("mcp", "demo", "Lib/Mod.lean", "xhigh"))
        self.assertEqual((auditor["card"], auditor["cards"], auditor["independence"], auditor["reasoning_effort"]),
                         (None, ["a", "b"], "independent", "ultra"))
        for stage, outcome in (("prescreen", "solved"), ("fill", "solved"), ("fill", "stuck"), ("card", "closed")):
            common.append_ledger_entry(cfg.ledger_path, dict(card="b", role="drafter", stage=stage,
                                      outcome=outcome, elapsed_s=100 if stage=="card" else 0.5))
        common.append_ledger_entry(cfg.ledger_path, dict(card="b", role="auditor", stage="canary", outcome="missed"))
        common.append_ledger_entry(cfg.ledger_path, dict(card="a", role="prover", stage="escalation", model="m"))
        common.append_ledger_entry(cfg.ledger_path, dict(card="a", role="prover", stage="escalation", model="z"))
        result = json.loads(self.cli("coverage_audit", "--root", self.work, "--ledger", "--by-card", "--json").stdout)
        by_card = result.pop("by_card")
        self.assertEqual(result, json.loads(self.cli("coverage_audit", "--root", self.work, "--ledger", "--json").stdout))
        self.assertEqual(result["audit"]["verdicts"]["MINOR"], 1)
        self.assertEqual(result["token_share"]["auditor"]["count"], 7)
        self.assertEqual(result["token_breakdown"]["prover"], dict(prompt_tokens=8, completion_tokens=5,
                                                                  cached_tokens=4, reasoning_tokens=3))
        a, b = by_card["a"], by_card["b"]
        for card in (a, b):
            self.assertEqual(card["auditor_verdicts"], {"MINOR": 1})
            self.assertEqual(card["batch_audits"], 1)
        self.assertEqual((a["prover_invoked"], a["prover_runs"]), (True, 3))
        self.assertEqual((b["prover_invoked"], b["prover_runs"]), (False, 0))
        self.assertEqual(a["roles"]["prover"], dict(runs=3, rounds=2, tokens=13, prompt_tokens=8,
                         completion_tokens=5, cached_tokens=4, reasoning_tokens=3, elapsed_s=2.5,
                         models=["m", "z"], efforts=["xhigh"]))
        self.assertEqual(a["roles"]["auditor"]["efforts"], ["ultra"])
        self.assertEqual(result["model_effort_summary"]["prover:z@xhigh"]["tokens"], 13)
        self.assertEqual(result["model_effort_summary"]["auditor:reader@ultra"]["tokens"], 7)
        self.assertEqual((a["total_tokens"], b["total_tokens"]), (17, 3))
        self.assertEqual((a["total_elapsed_s"], b["total_elapsed_s"]), (4, 3))
        self.assertEqual(b["roles"]["drafter"]["elapsed_s"], 1.5)
        self.assertEqual(b["canary_outcomes"], {"missed": 1})
        self.assertEqual([b[k] for k in ("drafter_prescreen_solved","drafter_fill_solved","drafter_fill_stuck")],
                         [1, 1, 1])
        self.assertEqual(a["roles"]["orchestrator"]["runs"], 1)

    def test_record_only_validation_and_normal_cli(self):
        cfg = common.load_config(root_override=self.work)
        for args in (["--role", "human", "--input", "unused", "--out", "unused"],
                     ["--role", "prover"], ["--role", "auditor", "--out", "unused"],
                     ["--role", "prover", "--input", "unused"],
                     ["--role", "prover", "--input", "unused", "--out", "unused", "--backend", "external"],
                     ["--record-only", "--role", "unknown"], ["--record-only", "--role", "human", "--no-ledger"],
                     ["--record-only", "--role", "human", "--elapsed-s", "nan"],
                     ["--record-only", "--role", "human", "--tokens", "-1"],
                     ["--record-only", "--role", "drafter", "--outcome", "first\nsecond"]):
            with self.subTest(args=args):
                self.cli("run_role", "--root", self.work, *args, expected=2)
        self.assertFalse(cfg.ledger_path.exists())
        cfg = common.load_config(self.copy_example(MINI) / "formalizer.toml")
        bundle = self.work / "bundle.md"
        bundle.write_text("## Card: a\n## Card: b\n", encoding="utf-8")
        meta = self.work / "canary.json"
        meta.write_text(json.dumps({"card": "a", "expected_defect": "example"}), encoding="utf-8")
        self.cli("run_role", "--config", cfg.config_path, "--role", "auditor", "--input", bundle,
                 "--out", self.work / "audit.md", "--cards", "a,b", "--canary-meta", meta, expected=1)
        row, canary = common.load_ledger(cfg.ledger_path)
        self.assertEqual(row["cards"], ["a", "b"])
        self.assertEqual((canary["cards"], canary["tokens"]), (row["cards"], 0))
        report = json.loads(self.cli("coverage_audit", "--config", cfg.config_path, "--by-card", "--json").stdout)
        for card in ["a", "b"]:
            self.assertEqual(report["by_card"][card]["canary_outcomes"], {"missed": 1})
        self.assertGreater(row["prompt_tokens"], 0)
        self.assertGreater(row["completion_tokens"], 0)
        self.assertEqual(row["tokens"], row["prompt_tokens"] + row["completion_tokens"])

    def test_worker_step_timing_and_usage_across_retries_and_candidates(self):
        cfg = common.load_config(root_override=self.work)
        cfg.math_dir.mkdir(parents=True)
        (cfg.math_dir / "sample.md").write_text("## Statement\nTwo targets.\n", encoding="utf-8")
        code = "theorem a : True := by sorry\ntheorem b : True := by sorry"
        usage = {"total_tokens": 7, "prompt_tokens": 4, "completion_tokens": 3,
                 "cached_tokens": 1, "completion_tokens_details": {"reasoning_tokens": 2}}
        calls = [("", usage), (code, usage), ("trivial", usage), ("trivial", usage)]
        args = ["worker", "--root", str(self.work), "--file", str(self.work / "Sample.lean"), "--mode", "draft",
                "--then-fill", "--write", "--card", "sample", "--n", "2"]
        with (patch.object(sys, "argv", args), patch.object(lean_worker, "utf8_stdout"),
              patch("sys.stdout", new_callable=io.StringIO), patch.object(lean_worker, "find_lake", return_value="lake"),
              patch.object(lean_worker, "call_role_backend", side_effect=calls),
              patch.object(lean_worker, "local_check", return_value=(True, "", "")),
              patch.object(lean_worker, "prescreen_and_goal", side_effect=[("trivial", ""), (None, "")]),
              patch.object(lean_worker.time, "monotonic", side_effect=[1, 6, 20, 22, 30, 33, 40, 47])):
            self.assertEqual(lean_worker.main(), 0)
        rows = common.load_ledger(cfg.ledger_path)
        self.assertEqual([(r["stage"], r["elapsed_s"]) for r in rows],
                         [("draft", 5), ("prescreen", 2), ("prescreen", 3), ("fill", 7), ("card", 0)])
        self.assertEqual([r["target"] for r in rows[1:4]], ["b:2", "a:1", "a:1"])
        for row in (rows[0], rows[3]):
            self.assertEqual([row[key] for key in ("tokens", *common.TOKEN_FIELDS)], [14, 8, 6, 2, 4])
        self.assertEqual((rows[0]["rounds"], rows[3]["rounds"]), (2, 1))

    def test_mock_json_and_sse(self):
        cfg = common.load_config(MINI / "formalizer.toml")
        prompt = "Mode: fill\nTarget: practice_arithmetic\nGoal: n + 2 ≤ 8"
        local = mock_response(prompt)
        self.assertEqual(local, "omega")
        with MockLLMServer() as url:
            for stream in (False, True):
                with self.subTest(stream=stream):
                    response, usage = common.call_role_backend(
                        cfg, "drafter", prompt, env={"DRAFTER_BASE_URL": url},
                        params={"stream": stream})
                    self.assertEqual(response, local)
                    self.assertEqual(usage, usage_for(prompt, local))
            response, usage = common.call_role_backend(
                cfg, "drafter", "Target: unsolved", env={"DRAFTER_BASE_URL": url},
                params={"stream": True})
            self.assertEqual(response, "")
            self.assertGreater(usage["prompt_tokens"], 0)

    def test_ledger_metadata_filter_and_aggregation(self):
        path = self.work / "ledger.jsonl"
        rows = [
            dict(ts="2026-01-01", card="a", target="t1", role="drafter", stage="prescreen", outcome="solved", tokens=0, prompt="do not store"),
            dict(ts="2026-01-02", card="a", target="t1", role="prover", stage="fill", outcome="solved", tokens=10),
            dict(ts="2026-01-02", card="b", role="drafter", stage="draft", outcome="passed", tokens=20, rounds=1),
            dict(ts="2026-01-02", card="b", role="human", stage="card", outcome="closed"),
            dict(ts="2026-01-02", role="auditor", stage="audit", outcome="CRITICAL", independence="degraded", tokens=30),
            dict(ts="2026-01-02", role="auditor", stage="audit-fix", outcome="candidate", rounds=2),
            dict(ts="2026-01-02", role="auditor", stage="canary", outcome="detected"),
            dict(ts="2026-01-02", role="auditor", stage="canary", outcome="missed"),
        ]
        for row in rows:
            common.append_ledger_entry(path, row)
        common.append_ledger_entry(path, {"role": "human"}, enabled=False)
        with path.open("a", encoding="utf-8") as f:
            f.write("invalid json\n")
        actual = common.load_ledger(path)
        self.assertEqual(len(actual), len(rows))
        self.assertNotIn("prompt", actual[0])
        self.assertEqual(len(common.load_ledger(path, "2026-01-02")), len(rows) - 1)
        metrics = ledger_metrics(actual)
        self.assertEqual(metrics["sorry_closure_attribution"]["prescreen"]["count"], 1)
        self.assertEqual(metrics["sorry_closure_attribution"]["prover"]["count"], 0)
        self.assertEqual(metrics["card_closure_attribution"]["human"]["percent"], 100)
        self.assertEqual(metrics["drafter_round_1_pass_rate"], 1)
        self.assertEqual(metrics["token_share"]["auditor"]["percent"], 50)
        self.assertEqual(metrics["audit"]["canary_recall_rate"], .5)
        self.assertEqual(metrics["audit"]["average_fix_rounds"], 2)
        self.assertEqual(metrics["audit"]["degraded"], 1)
        output = self.cli("coverage_audit", "--ledger", "--ledger-path", path, "--json")
        self.assertEqual(json.loads(output.stdout), metrics)

    def test_default_user_agent_and_http_error_diagnostics(self):
        import io, urllib.error
        cfg = common.load_config(MINI / "formalizer.toml")
        captured = {}
        class FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"choices":[{"message":{"content":"ok"}}],"usage":{}}'
        def fake_urlopen(req, timeout=180):
            captured["ua"] = req.get_header("User-agent")
            return FakeResp()
        with patch.object(common.urllib.request, "urlopen", side_effect=fake_urlopen):
            text, _ = common.call_role_backend(cfg, "drafter", "hi", backend="api",
                                               env={"DRAFTER_BASE_URL": "http://example.invalid/v1"},
                                               params={"stream": False})
        self.assertEqual(text, "ok")
        self.assertTrue(captured.get("ua", "").startswith("agentic-lean4-formalizer/"))
        err = urllib.error.HTTPError("http://example.invalid", 403, "Forbidden", {},
                                     io.BytesIO(b"error code: 1010 Bearer secret-token"))
        try:
            msg = common.describe_backend_error(err)
        finally:
            err.close()
        self.assertIn("HTTP 403 Forbidden", msg)
        self.assertIn("1010", msg)
        self.assertNotIn("secret-token", msg)
        self.assertIn("Bearer <redacted>", msg)

    def test_canary_expected_any_and_inline_prefix_declarations(self):
        verdict = {"verdict": "CRITICAL", "findings": [
            {"card": "input-scope-drift", "verdict": "CRITICAL",
             "defect": "PositiveInput implies 0 < 0 and is uninhabited.", "changes_statement": False}]}
        meta = {"card": "input-scope-drift", "expected_defect": "input scope drift",
                "expected_any": ["input scope drift", "0 < 0", "uninhabited"]}
        self.assertTrue(canary_detected(verdict, meta))
        self.assertFalse(canary_detected({"verdict": "PASS", "findings": []}, meta))
        self.assertFalse(canary_detected({"verdict": "MINOR", "findings": [
            {"card": "input-scope-drift", "verdict": "MINOR", "defect": "typo", "changes_statement": False}]}, meta))
        mod = self.work / "InlinePrefix.lean"
        mod.write_text("""namespace Demo
include a b in theorem inline_inc : True := trivial
omit a in @[simp] lemma inline_omit : True := trivial
set_option maxHeartbeats 400000 in theorem inline_opt : True := trivial
end Demo
""", encoding="utf-8")
        decls = {d["full_name"] for d in common.source_declarations(mod)}
        self.assertEqual(decls, {"Demo.inline_inc", "Demo.inline_omit", "Demo.inline_opt"})
        ev = source_evidence(mod, decls, 32)
        self.assertNotIn("Signatures not found", ev)

    def test_reasoning_effort_extraction_and_auto_logging(self):
        from types import SimpleNamespace
        self.assertEqual(common.role_reasoning_effort(SimpleNamespace(params={"reasoning_effort": "low"})), "low")
        self.assertEqual(common.role_reasoning_effort(
            SimpleNamespace(argv=["tool", "-c", 'model_reasoning_effort="xhigh"'])), "xhigh")
        self.assertEqual(common.role_reasoning_effort(
            SimpleNamespace(argv=["tool", "--reasoning-effort=high"])), "high")
        self.assertEqual(common.role_reasoning_effort(
            SimpleNamespace(argv=["tool", "--effort", "ultra"])), "ultra")
        self.assertIsNone(common.role_reasoning_effort(SimpleNamespace(params={}, argv=["tool"])))
        config = self.work / "formalizer.toml"
        config.write_text(
            '[roles.drafter]\nbackend="mock"\nmodel="m-draft"\nparams={ reasoning_effort="low" }\n'
            '[roles.auditor]\nbackend="mock"\nmodel="m-audit"\nparams={ reasoning_effort="xhigh" }\n',
            encoding="utf-8",
        )
        bundle = self.work / "bundle.md"
        bundle.write_text("## Card: a\n", encoding="utf-8")
        self.cli("run_role", "--config", config, "--role", "auditor", "--input", bundle,
                 "--out", self.work / "audit.md", "--card", "a")
        self.cli("run_role", "--config", config, "--role", "auditor", "--input", bundle,
                 "--out", self.work / "audit2.md", "--card", "a", "--effort", "ultra")
        rows = common.load_ledger(self.work / ".formalizer" / "ledger.jsonl")
        self.assertEqual([r["reasoning_effort"] for r in rows], ["xhigh", "ultra"])
        # Verify lean_worker records configured effort on model steps and None on local prescreen
        cfg = common.load_config(config)
        cfg.math_dir.mkdir(parents=True, exist_ok=True)
        (cfg.math_dir / "sample.md").write_text("## Statement\nOne target.\n", encoding="utf-8")
        code = "theorem a : True := by sorry"
        args = ["worker", "--config", str(config), "--file", str(self.work / "Sample.lean"),
                "--mode", "draft", "--then-fill", "--write", "--card", "sample", "--n", "1"]
        with (patch.object(sys, "argv", args), patch.object(lean_worker, "utf8_stdout"),
              patch("sys.stdout", new_callable=io.StringIO), patch.object(lean_worker, "find_lake", return_value="lake"),
              patch.object(lean_worker, "call_role_backend", return_value=(code, {})),
              patch.object(lean_worker, "local_check", return_value=(True, "", "")),
              patch.object(lean_worker, "prescreen_and_goal", return_value=("trivial", ""))):
            self.assertEqual(lean_worker.main(), 0)
        worker_rows = common.load_ledger(cfg.ledger_path)[2:]
        self.assertEqual([(r["stage"], r["reasoning_effort"]) for r in worker_rows],
                         [("draft", "low"), ("prescreen", None), ("card", "low")])

    def test_record_only_from_transcript_formats(self):
        # 1. Antigravity transcript with mid-window model/effort switch + exclusive --since + gap capping
        ag = self.work / "ag.jsonl"
        ag.write_text("\n".join(json.dumps(r) for r in [
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-08T01:00:00Z",
             "model": "m-alpha-high", "input_tokens": 50, "cache_read_tokens": 50, "output_tokens": 10},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-08T01:00:10Z",
             "model": "m-alpha-xhigh", "input_tokens": 100, "cache_read_tokens": 900, "output_tokens": 25},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-08T01:05:10Z",
             "model": "m-alpha-xhigh", "input_tokens": 200, "cache_read_tokens": 1800, "output_tokens": 50},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-08T01:05:15Z",
             "model": "m-beta-high", "input_tokens": 80, "cache_read_tokens": 420, "output_tokens": 20},
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-08T02:00:00Z",
             "model": "m-beta-high", "input_tokens": 999, "cache_read_tokens": 0, "output_tokens": 99},
        ]) + "\n", encoding="utf-8")
        dry = self.cli("run_role", "--root", self.work, "--record-only", "--role", "orchestrator",
                       "--card", "c1", "--from-transcript", ag,
                       "--since", "2026-12-08T01:00:00Z", "--until", "2026-12-08T01:10:00Z", "--dry-run")
        preview = json.loads(dry.stdout)
        self.assertEqual(len(preview), 2)
        self.assertFalse((self.work / ".formalizer" / "ledger.jsonl").exists())
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "orchestrator",
                 "--card", "c1", "--from-transcript", ag,
                 "--since", "2026-12-08T01:00:00Z", "--until", "2026-12-08T01:10:00Z")
        rows = common.load_ledger(self.work / ".formalizer" / "ledger.jsonl")
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["backend"], rows[0]["stage"], rows[0]["outcome"]),
                         ("antigravity", "orchestration", "completed"))
        self.assertEqual((rows[0]["model"], rows[0]["reasoning_effort"], rows[0]["rounds"]),
                         ("m-alpha", "xhigh", 2))
        self.assertEqual((rows[0]["prompt_tokens"], rows[0]["cached_tokens"],
                          rows[0]["completion_tokens"], rows[0]["tokens"], rows[0]["elapsed_s"]),
                         (3000, 2700, 75, 3075, 20.0))
        self.assertEqual((rows[1]["model"], rows[1]["reasoning_effort"], rows[1]["rounds"], rows[1]["tokens"]),
                         ("m-beta", "high", 1, 520))

        # 2. Claude Code transcript with duplicate streaming message.id and cache_creation_input_tokens
        cc = self.work / "cc.jsonl"
        cc.write_text("\n".join(json.dumps(r) for r in [
            {"type": "assistant", "timestamp": "2026-12-08T03:00:00Z",
             "message": {"id": "msg_1", "model": "claude-demo",
                         "usage": {"input_tokens": 10, "cache_read_input_tokens": 100,
                                   "cache_creation_input_tokens": 20, "output_tokens": 5}}},
            {"type": "assistant", "timestamp": "2026-12-08T03:00:02Z",
             "message": {"id": "msg_1", "model": "claude-demo",
                         "usage": {"input_tokens": 10, "cache_read_input_tokens": 100,
                                   "cache_creation_input_tokens": 20, "output_tokens": 30}}},
            {"type": "assistant", "timestamp": "2026-12-08T03:00:12Z",
             "message": {"id": "msg_2", "model": "claude-demo",
                         "usage": {"input_tokens": 15, "cache_read_input_tokens": 200,
                                   "cache_creation_input_tokens": 0, "output_tokens": 40}}},
        ]) + "\n", encoding="utf-8")
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "orchestrator",
                 "--card", "c2", "--from-transcript", cc)
        cc_row = common.load_ledger(self.work / ".formalizer" / "ledger.jsonl")[-1]
        self.assertEqual((cc_row["backend"], cc_row["model"], cc_row["rounds"]),
                         ("claude-code", "claude-demo", 2))
        self.assertEqual((cc_row["prompt_tokens"], cc_row["cached_tokens"],
                          cc_row["completion_tokens"], cc_row["tokens"], cc_row["elapsed_s"]),
                         (345, 300, 70, 415, 10.0))

        # 3. Codex rollout transcript: turn_context before --since + duplicate token_count dedup
        cx = self.work / "cx.jsonl"
        cx.write_text("\n".join(json.dumps(r) for r in [
            {"timestamp": "2026-12-08T04:00:00Z", "type": "turn_context",
             "payload": {"model": "codex-demo", "effort": "xhigh"}},
            {"timestamp": "2026-12-08T04:01:00Z", "type": "event_msg",
             "payload": {"type": "token_count", "info": {
                 "last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800,
                                      "output_tokens": 40, "reasoning_output_tokens": 15, "total_tokens": 1040},
                 "total_token_usage": {"input_tokens": 1000, "output_tokens": 40, "total_tokens": 1040}}}},
            {"timestamp": "2026-12-08T04:01:01Z", "type": "event_msg",
             "payload": {"type": "token_count", "info": {
                 "last_token_usage": {"input_tokens": 1000, "cached_input_tokens": 800,
                                      "output_tokens": 40, "reasoning_output_tokens": 15, "total_tokens": 1040},
                 "total_token_usage": {"input_tokens": 1000, "output_tokens": 40, "total_tokens": 1040}}}},
            {"timestamp": "2026-12-08T04:01:09Z", "type": "event_msg",
             "payload": {"type": "token_count", "info": {
                 "last_token_usage": {"input_tokens": 2000, "cached_input_tokens": 1700,
                                      "output_tokens": 60, "reasoning_output_tokens": 25, "total_tokens": 2060},
                 "total_token_usage": {"input_tokens": 3000, "output_tokens": 100, "total_tokens": 3100}}}},
        ]) + "\n", encoding="utf-8")
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "prover",
                 "--card", "c3", "--from-transcript", cx, "--since", "2026-12-08T04:00:30Z")
        cx_row = common.load_ledger(self.work / ".formalizer" / "ledger.jsonl")[-1]
        self.assertEqual((cx_row["backend"], cx_row["model"], cx_row["reasoning_effort"], cx_row["rounds"]),
                         ("codex", "codex-demo", "xhigh", 2))
        self.assertEqual((cx_row["prompt_tokens"], cx_row["cached_tokens"],
                          cx_row["completion_tokens"], cx_row["reasoning_tokens"], cx_row["tokens"], cx_row["elapsed_s"]),
                         (3000, 2500, 100, 40, 3100, 9.0))

        # 4. Guardrails: conflicting manual counts, multi-bucket --elapsed-s, and empty window
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "orchestrator",
                 "--from-transcript", ag, "--tokens", "10", expected=2)
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "orchestrator",
                 "--from-transcript", ag, "--since", "2026-12-08T01:00:00Z", "--until", "2026-12-08T01:10:00Z",
                 "--elapsed-s", "5", expected=2)
        self.cli("run_role", "--root", self.work, "--record-only", "--role", "orchestrator",
                 "--from-transcript", ag, "--since", "2026-12-08T09:00:00Z", expected=2)
