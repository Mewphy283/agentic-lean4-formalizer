"""Independent downstream, diagnostic and isolation controls on small local projects."""
import json
import hashlib
from support import MINI, WorkspaceTest
from scripts._common import find_lake, load_config, read_text
from scripts._contract import load_contract
from scripts.check_repair import replay


class ContractTests(WorkspaceTest):
    def test_contract_validation(self):
        p = self.work/"contract.json"
        original = json.loads(read_text(MINI/"contract.json"))
        linked = {"Blueprint/TriangularBound.lean": {"Blueprint.triangular_bound"}}
        for changes in ({"type":""}, {"use_term":"by sorry"}, {"use_term":"by decide"},
                        {"module":"Another"}, {"name":"bad\n#eval 1"}, {"type":"True -- ok"}):
            doc = dict(original, targets=[dict(original["targets"][0], **changes)])
            p.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_contract(p, None, linked)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            load_contract(MINI/"contract.json", "0"*64, linked)

    def test_repair_cases(self):
        for before, after, expected in [
                ("bad", "broken", (False, True, False)), ("fixed", "broken", (True, True, False)),
                ("fixed", "ok", (True, False, True)), ("bad", "ok", (False, False, False)),
                ("timeout", "ok", (None, False, None))]:
            report = replay(("", "bad", "ok"), ("", before, after), ("", "fixed", "ok"),
                            lambda text: dict(passed=None if "timeout" in text else text=="fixedok"))
            self.assertEqual((report["target_fixed"], report["new_outside_failure"], report["whole_passed"]), expected)
        conflict = replay(("", "bad", "ok"), ("", "new", "edit"), ("", "fixed", "ok"),
                          lambda text: dict(passed=text not in ("badok","newedit")))
        self.assertIsNone(conflict["target_fixed"])
        self.assertIsNone(conflict["new_outside_failure"])
        with self.assertRaises(ValueError):
            replay(("", "bad", "ok"), ("", "new", "edit"), ("", "fixed", "different"), None)


class LiveChecks(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.mini = self.copy_example(MINI)
        self.lake = find_lake(load_config(self.mini/"formalizer.toml"))
        if not self.lake or not self.lake.is_file():
            self.skipTest("Lake unavailable")
        self.args = ["--root", self.mini, "--lake", self.lake]

    def test_rename_include_downstream_and_bundle(self):
        contract = self.mini/"contract.json"
        sha = hashlib.sha256(contract.read_bytes()).hexdigest()
        mod = self.mini/"lean/Blueprint/TriangularBound.lean"
        renamed = read_text(mod).replace("input :", "premise :").replace("input.formula", "premise.formula")
        mod.write_text(renamed, encoding="utf-8")
        report = self.work/"report.json"
        self.cli("verify", *self.args, "--contract", contract, "--contract-sha256", sha, "--contract-report", report)
        result = json.loads(read_text(report))
        self.assertTrue(result["passed"])
        self.assertIn("body references", result["probe"])
        self.assertEqual(result["mathematical_review"], "pending")
        self.assertEqual(result["targets"][0]["downstream"].count("import "), 1)
        card = self.mini/"cards/math/triangular-bound.md"
        card.write_text(read_text(card)+"\nsolver=SECRET-ROLE\nhistory=SECRET-PROOF\n",encoding="utf-8")
        bundle = self.work/"bundle.md"
        self.cli("audit_bundle", *self.args, "triangular-bound", "--contract", contract, "--strict",
                 "--contract-report",report,"--out", bundle)
        text = read_text(bundle)
        self.assertIn("### Expected types", text)
        for forbidden in ("SECRET-", "Coverage:", "omega", "## Proof", "premise.formula"):
            self.assertNotIn(forbidden, text)
        self.cli("audit_bundle", *self.args, "closed-form-input", "--max-def-lines", 1,
                 "--strict", "--out", self.work/"truncated.md", expected=2)
        self.assertFalse((self.work/"truncated.md").exists())
        invalid = json.loads(read_text(contract))
        invalid["targets"][0]["use_term"] = "fun h => $decl h 4"
        bad = self.work/"bad.json"
        bad.write_text(json.dumps(invalid), encoding="utf-8")
        self.assertIn("downstream failed",self.cli("verify", *self.args, "--contract", bad, expected=1).stdout)
        # This remains a valid Lean proof with a stronger, unapproved premise.
        mod.write_text(renamed.replace("theorem triangular_bound",
            "variable (extra : True)\ninclude extra in\ntheorem triangular_bound"),encoding="utf-8")
        fail = self.work/"fail.json"
        self.cli("verify", *self.args, "--contract", contract, "--contract-report", fail, expected=1)
        result = json.loads(read_text(fail))
        self.assertFalse(result["passed"])
        self.assertEqual(result["build"], "passed")
        self.assertIn("True", result["probe"])
        self.assertIn("mismatch", result["targets"][0]["log"].lower())
        self.cli("audit_bundle", *self.args, "triangular-bound", "--contract", contract, "--strict",
                 "--contract-report", report, "--out", self.work/"stale.md", expected=2)

    def test_replay_and_names(self):
        args = list(self.args)
        for key, proof, other in (("parent","rfl","0"), ("reference","trivial","0"), ("child","trivial","true")):
            path = self.work/(key+".lean")
            path.write_text(f"theorem demo : True := by {proof}\ndef n : Nat := {other}\n", encoding="utf-8")
            args.extend(["--"+key, path, "--"+key+"-lines", "1:1"])
        report = self.work/"report.json"
        self.cli("check_repair", *args, "--out", report, expected=1)
        data = json.loads(read_text(report))
        self.assertIs(data["target_fixed"], True)
        self.assertIs(data["new_outside_failure"], True)
        self.assertIs(data["whole_passed"], False)
        header = self.work/"header.lean"
        header.write_text("import Lean\ndef First.common := 1\ndef Second.common := true\nopen First Second\n", encoding="utf-8")
        result = self.cli("check_repair", *self.args, "--header", header, "--names", "common")
        for name, typ in (("First","Nat"), ("Second","Bool")):
            self.assertIn(f"RESOLVE common {name}.common : {typ}", result.stdout)
