"""Live dependency-free Lean tests, skipped only if Lake cannot be located."""
import json
from pathlib import Path
import unittest

from support import MINI, YONEDA, AUDIT, DEFECTS, WorkspaceTest
from scripts._common import find_lake, load_config, load_ledger, read_text, run_lean
from scripts.lean_worker import find_sorry_targets, splice_sorry, tactics_from
from scripts.mock_llm_server import MockLLMServer


class LeanIntegrationTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.lake = find_lake(load_config(MINI / "formalizer.toml"))
        if self.lake is None or not self.lake.is_file():
            self.skipTest("Lake is not installed or the configured executable is missing")

    def build(self, example, card=None):
        args = ["--config", example / "formalizer.toml", "--strict", "--list", "--lake", self.lake]
        if card:
            args.extend(["--card", card])
        return self.cli("verify", *args)

    def test_strict_verification_and_expanded_types(self):
        mini = self.copy_example(MINI)
        audit = self.copy_example(AUDIT)
        strict = self.build(mini)
        self.assertIn("Verified 6 linked declarations", strict.stdout)
        self.assertIn("Blueprint.triangular_bound", strict.stdout)
        self.assertIn("Verified 18 linked declarations", self.build(audit).stdout)
        bundle = self.work / "expanded.md"
        self.cli("audit_bundle", "--config", mini / "formalizer.toml",
                 "triangular-numbers", "closed-form-input", "triangular-bound",
                 "--out", bundle, "--canary", audit, "--lake", self.lake)
        evidence = read_text(bundle)
        self.assertEqual(evidence.count("### Expanded types"), 4)
        self.assertNotIn("Expanded types unavailable", evidence)
        self.assertIn("Blueprint.triangular_bound : Blueprint.ClosedFormInput", evidence)
        self.assertIn("AuditDemo.PositiveInput", evidence)
        self.assertNotIn("omega", evidence)
        self.assertNotIn("sorry", evidence)

    def test_yoneda_strict_verification_and_expanded_types(self):
        yoneda = self.copy_example(YONEDA)
        result = self.build(yoneda)
        self.assertIn("Verified 15 linked declarations", result.stdout)
        self.assertIn("Yoneda.yonedaTo_natural_F", result.stdout)
        self.assertIn("Yoneda.yonedaTo_natural_A", result.stdout)
        bundle = self.work / "yoneda.md"
        self.cli("audit_bundle", "--config", yoneda / "formalizer.toml",
                 "categories-and-functors", "representable-functor",
                 "yoneda-lemma", "yoneda-fully-faithful", "--out", bundle,
                 "--lake", self.lake)
        evidence = read_text(bundle)
        self.assertEqual(evidence.count("### Expanded types"), 4)
        self.assertNotIn("Expanded types unavailable", evidence)
        self.assertNotIn("Signatures not found", evidence)
        self.assertNotIn("-- [TRUNCATED", evidence)
        self.assertIn("naturality :", evidence)
        for decl in ("yoneda_left_inv", "yoneda_right_inv", "yonedaTo_natural_F",
                     "yonedaTo_natural_A", "yonedaEmbedding_left_inv",
                     "yonedaEmbedding_right_inv"):
            self.assertIn("@Yoneda." + decl + " : ∀ {C : Yoneda.SmallCat}", evidence)

    def test_all_audit_defects_expanded_types(self):
        audit = self.copy_example(AUDIT)
        self.build(audit)
        bundle = self.work / "all-defects.md"
        self.cli("audit_bundle", "--config", audit / "formalizer.toml",
                 *DEFECTS, "--out", bundle, "--lake", self.lake)
        evidence = read_text(bundle)
        self.assertEqual(evidence.count("### Expanded types"), 6)
        self.assertNotIn("Expanded types unavailable", evidence)
        self.assertNotIn("Signatures not found", evidence)
        self.assertNotIn("-- [TRUNCATED", evidence)
        for card in DEFECTS:
            self.assertIn("## Card: " + card, evidence)
        self.assertIn("structure NatMap", evidence)
        self.assertNotIn("naturality :", evidence)
        self.assertIn("@AuditDemo.invMap : {C : AuditDemo.SimpleCat}", evidence)
        for decl in ("invMap_left_inv", "invMap_right_inv"):
            self.assertIn("@AuditDemo." + decl + " : ∀ {C : AuditDemo.SimpleCat}", evidence)

    def test_strict_rejects_imported_sorry_even_without_card_link(self):
        mini = self.copy_example(MINI)
        module = mini / "lean" / "Blueprint.lean"
        module.write_text(read_text(module) + "\ntheorem unlinked_placeholder : True := by\n  sorry\n",
                          encoding="utf-8")
        args = ("--config", mini / "formalizer.toml", "--lake", self.lake, "--strict")
        first = self.cli("verify", *args, expected=1)
        self.assertIn("sorry", first.stdout)
        # Cached builds must not turn strict warnings into a green report.
        second = self.cli("verify", *args, expected=1)
        self.assertIn("sorry", second.stdout)

    def test_worker_prescreen_mock_fill_stuck_and_prover(self):
        mini = self.copy_example(MINI)
        self.build(mini)
        config = mini / "formalizer.toml"
        cfg = load_config(config)
        practice = mini / "lean" / "Blueprint" / "Practice.lean"
        original = read_text(MINI / "lean" / "Blueprint" / "Practice.lean")
        self.assertEqual(len(find_sorry_targets(original)), 2)
        stuck = self.work / "stuck.md"
        with MockLLMServer() as url:
            result = self.cli("lean_worker", "--config", config, "--lake", self.lake,
                              "--file", practice, "--role", "drafter", "--write",
                              "--n", "1", "--rounds", "2", "--export-stuck", stuck,
                              "--card", "triangular-bound", expected=1,
                              env={"DRAFTER_BASE_URL": url})
            self.assertIn("practice_arithmetic: prescreen passed", result.stdout)
            partial = read_text(practice)
            leftovers = find_sorry_targets(partial)
            self.assertEqual([t[1] for t in leftovers], ["practice_stuck"])
            handoff = read_text(stuck)
            self.assertIn("## Target: practice_stuck", handoff)
            self.assertIn("Last error:", handoff)
            self.assertIn("rfl", handoff)
            self.assertIn("a * b = b * a", handoff)
            rows = load_ledger(cfg.ledger_path)
            self.assertTrue(any(r["stage"] == "prescreen" and r["outcome"] == "solved"
                                and r["tokens"] == 0 for r in rows))
            self.assertTrue(any(r["stage"] == "fill" and r["outcome"] == "stuck"
                                and r["rounds"] == 2 and r["tokens"] > 0 for r in rows))
            candidate = self.work / "prover.md"
            self.cli("run_role", "--config", config, "--role", "prover",
                     "--input", stuck, "--out", candidate, "--card", "triangular-bound",
                     env={"PROVER_BASE_URL": url})
            proposal = read_text(candidate).split("\n\n", 1)[1].strip()
            solved = splice_sorry(partial, leftovers[0], proposal)
            lean = run_lean(self.lake, cfg.lean_dir, solved)
            self.assertEqual(lean.returncode, 0, lean.stdout + lean.stderr)
            self.assertFalse(find_sorry_targets(solved))
            # Force a successful mock fill (without the zero-token prescreen).
            arithmetic = self.work / "Arithmetic.lean"
            arithmetic.write_text(original.split("theorem practice_stuck")[0] + "end Blueprint\n",
                                  encoding="utf-8")
            self.cli("lean_worker", "--config", config, "--lake", self.lake,
                     "--file", arithmetic, "--no-prescreen", "--write", "--n", "1",
                     "--rounds", "1", env={"DRAFTER_BASE_URL": url})
            self.assertFalse(find_sorry_targets(read_text(arithmetic)))
            self.cli("lean_worker", "--config", config, "--lake", self.lake,
                     "--smoke", "--n", "1", "--rounds", "1",
                     env={"DRAFTER_BASE_URL": url})
            spec = self.work / "spec.md"
            spec.write_text("theorem add_zero_test (n : Nat) : n + 0 = n\n", encoding="utf-8")
            draft = self.work / "Draft.lean"
            self.cli("lean_worker", "--config", config, "--lake", self.lake,
                     "--mode", "draft", "--spec", spec, "--file", draft, "--write",
                     "--max-fix-rounds", "0", env={"DRAFTER_BASE_URL": url})
            self.assertIn("import Lean", read_text(draft))
            self.assertNotIn("Mathlib", read_text(draft))
            self.assertFalse(find_sorry_targets(read_text(draft)))
        self.assertEqual(read_text(MINI / "lean" / "Blueprint" / "Practice.lean"), original)
        self.assertTrue(any(r["stage"] == "fill" and r["outcome"] == "solved" and r["tokens"] > 0
                            for r in load_ledger(cfg.ledger_path)))
        metrics = json.loads(self.cli("coverage_audit", "--config", config, "--ledger", "--json").stdout)
        self.assertGreater(metrics["sorry_closure_attribution"]["prescreen"]["count"], 0)
        self.assertGreater(metrics["sorry_closure_attribution"]["drafter"]["count"], 0)

    def test_indented_tactic_extraction_and_lean_check(self):
        mini = self.copy_example(MINI)
        cfg = load_config(mini / "formalizer.toml")
        skeleton = "theorem or_comm_demo (p q : Prop) : p ∨ q → q ∨ p := by\n  sorry\n"
        target = find_sorry_targets(skeleton)[0]
        good = tactics_from("```lean\n  intro h\n  cases h with\n  | inl hp =>\n    exact Or.inr hp\n  | inr hq =>\n    exact Or.inl hq\n```")
        bad = tactics_from("```lean\n  intro h\n  cases h with\n  | inl hp =>\n    exact Or.inl hp\n  | inr hq =>\n    exact Or.inr hq\n```")
        self.assertEqual(run_lean(self.lake, cfg.lean_dir, splice_sorry(skeleton, target, good)).returncode, 0)
        self.assertNotEqual(run_lean(self.lake, cfg.lean_dir, splice_sorry(skeleton, target, bad)).returncode, 0)
