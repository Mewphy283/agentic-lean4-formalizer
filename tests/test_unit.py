"""Fast unit regressions for card parsing, evidence and workflow policy."""
import json
import os
from pathlib import Path
from unittest.mock import patch

from support import ROOT, MINI, AUDIT, WorkspaceTest
from scripts import _common as common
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
