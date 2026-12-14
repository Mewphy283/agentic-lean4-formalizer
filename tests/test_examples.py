"""CLI acceptance tests: static examples and canary audit workflow."""
import json

from support import MINI, YONEDA, AUDIT, DEFECTS, WorkspaceTest
from scripts._common import load_ledger, read_text
from scripts.mock_llm_server import MockLLMServer
from scripts.run_role import parse_verdict


class StaticExamplesTests(WorkspaceTest):
    def test_card_checks_coverage_and_briefs(self):
        for example, card, number in ((MINI, "triangular-bound", 3),
                                      (YONEDA, "yoneda-lemma", 4),
                                      (AUDIT, "quantifier-swap", 6)):
            with self.subTest(example=example.name):
                config = example / "formalizer.toml"
                result = self.cli("check_cards", "--config", config)
                self.assertIn("0 error(s)", result.stdout)
                result = self.cli("coverage_audit", "--config", config, "--show-core", "--json")
                coverage = json.loads(result.stdout)
                self.assertEqual(coverage["total_math_cards"], number)
                self.assertEqual(coverage["coverage"]["open"], 0)
                target = next(iter(coverage["targets"].values()))
                self.assertEqual(target["complete"], 1)
                self.assertEqual(target["details"][0]["math_closure"], number)
                self.assertEqual(target["details"][0]["remaining_total"], 0)
                if example == YONEDA:
                    self.assertEqual(coverage["coverage"],
                                     {"full": 2, "partial": 0, "input": 0, "setting": 2, "open": 0})
                hints = self.work / (example.name + "-hints.lean")
                result = self.cli("card_brief", "--config", config, "--card", card, "--hints-out", hints)
                self.assertIn("Coverage: full", result.stdout)
                self.assertIn("theorem ", read_text(hints))
                bundle = self.work / (example.name + ".md")
                self.cli("audit_bundle", "--config", config, card,
                         "--out", bundle, "--no-expanded-types")
                self.assertIn("## Card: " + card, read_text(bundle))
                self.assertNotIn("### Expanded types", read_text(bundle))
                self.assertNotIn("## Proof", read_text(bundle))

    def test_canary_injection_all_six_via_http_and_ledger(self):
        config = MINI / "formalizer.toml"
        # Distinct scratch ledger; original examples are never edited.
        run_config = self.copy_example(MINI) / "formalizer.toml"
        ledger = run_config.parent / ".formalizer" / "ledger.jsonl"
        with MockLLMServer() as url:
            for card in DEFECTS:
                with self.subTest(card=card):
                    canary = AUDIT / "cards" / "math" / (card + ".md")
                    bundle = self.work / (card + ".md")
                    metadata = self.work / (card + "-scoring.json")
                    self.cli("audit_bundle", "--config", config, "triangular-bound",
                             "--canary", canary, "--canary-meta", metadata,
                             "--out", bundle, "--no-expanded-types")
                    meta = json.loads(read_text(metadata))
                    self.assertEqual(meta["card"], card)
                    evidence = read_text(bundle)
                    self.assertIn("## Card: " + card, evidence)
                    self.assertNotIn("expected_defect", evidence)
                    self.assertNotIn("Expected findings", evidence)
                    out = self.work / (card + "-audit.md")
                    self.cli("run_role", "--config", run_config, "--role", "auditor",
                             "--input", bundle, "--out", out, "--canary-meta", metadata,
                             "--card", card, "--contributor-model", "mock-drafter", env={"AUDITOR_BASE_URL": url})
                    verdict, _ = parse_verdict(read_text(out))
                    self.assertEqual(verdict["verdict"], "needs-human" if card in {"quantifier-swap", "strictness-drift"} else "CRITICAL")
                    self.assertEqual([f["card"] for f in verdict["findings"]], [card])
                    finding = verdict["findings"][0]
                    self.assertEqual(finding["changes_statement"], card in {"quantifier-swap", "strictness-drift"})
                    if card == "missing-naturality":
                        self.assertIn("NatMap", finding["defect"])
                        self.assertIn("invMap", finding["defect"])
                        self.assertIn("structure NatMap", evidence)
                        self.assertNotIn("naturality :", evidence)
        metrics = json.loads(self.cli("coverage_audit", "--config", run_config, "--ledger", "--json").stdout)
        self.assertEqual(metrics["audit"]["canary_recall_rate"], 1)
        self.assertEqual(metrics["audit"]["verdicts"]["CRITICAL"], 4)
        self.assertEqual(metrics["audit"]["verdicts"]["needs-human"], 2)
        rows = load_ledger(ledger)
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(r["stage"] == "canary" and r["outcome"] == "detected" for r in rows), 6)
        self.assertTrue(all(r["independence"] == "independent" for r in rows))

    def test_auditor_cli_rejection_degradation_and_missed_canary(self):
        config = self.copy_example(MINI) / "formalizer.toml"
        bundle = self.work / "bundle.md"
        self.cli("audit_bundle", "--config", config, "triangular-bound",
                 "--canary", AUDIT, "--out", bundle, "--no-expanded-types")
        meta = bundle.with_suffix(".canary.json")
        self.assertTrue(meta.is_file())
        out = self.work / "audit.md"
        args = ("--config", config, "--role", "auditor", "--model", "mock-prover",
                "--input", bundle, "--out", out, "--canary-meta", meta)
        rejected = self.cli("run_role", *args, expected=2)
        self.assertIn("overlaps", rejected.stderr)
        self.assertFalse(out.exists())
        accepted = self.cli("run_role", *args, "--allow-same-auditor")
        self.assertIn("(degraded)", accepted.stdout)
        self.assertIn("independence: degraded", read_text(out))
        # A wrong expected defect must lower the measured recall.
        meta.write_text(json.dumps({"card": "input-scope-drift", "expected_defect": "unrelated"}), encoding="utf-8")
        original = out.read_bytes()
        self.cli("run_role", *args, "--allow-same-auditor", expected=2)
        second = [self.work / "second.md" if v == out else v for v in args]
        missed = self.cli("run_role", *second, "--allow-same-auditor", expected=1)
        self.assertEqual(out.read_bytes(), original)
        self.assertIn("missed", missed.stdout)
        audit = json.loads(self.cli("coverage_audit", "--config", config, "--ledger", "--json").stdout)["audit"]
        self.assertEqual(audit["degraded"], 2)
        self.assertEqual(audit["canary_recall_rate"], .5)
