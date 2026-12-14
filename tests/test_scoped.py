"""Local edits, delivery and measurement must have distinct effects."""
import hashlib
import json
import subprocess
from unittest.mock import patch

from support import MINI, WorkspaceTest
from scripts import lean_worker as worker
from scripts._common import find_lake, load_config, load_ledger, read_text
from scripts.audit_bundle import source_evidence


class LocalWorkflow(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.mini = self.copy_example(MINI)
        self.args = ["--root", self.mini]
        self.cfg = load_config(root_override=self.mini)

    def test_reuse_bounded_by_invocation_and_exact_input(self):
        ok = subprocess.CompletedProcess([], 0, "", "")
        bad = subprocess.CompletedProcess([], 1, "<stdin>:1:2: error: type mismatch", "")
        with patch.object(worker, "run_lean", side_effect=[ok,bad,ok]) as run:
            for text in ("x", "x", "y", "y"):
                self.assertEqual(worker.local_check(text, "lake", self.cfg)[0], text == "x")
            worker.local_check("x", "lake", load_config(root_override=self.mini))
            self.assertEqual(run.call_count, 3)

    def test_policy_distinguishes_a_message_from_a_command(self):
        forbidden = self.cfg.policy.forbidden
        self.assertEqual(worker.check_forbidden('def word : String := "unsafe"', forbidden), [])
        self.assertIn("unsafe",worker.check_forbidden('unsafe def f := "x"', forbidden))
        self.assertIn("sorry",worker.check_forbidden('def f := s!"{sorry}"', forbidden))

    def test_unknown_failure_is_retried(self):
        with patch.object(worker, "run_lean", side_effect=[
                subprocess.TimeoutExpired([], 1), OSError("unavailable"),
                subprocess.CompletedProcess([], 1, "", "missing package"),
                subprocess.CompletedProcess([], 0, "", "")]):
            self.assertEqual([worker.local_check("x", "lake", self.cfg)[0] for _ in range(4)],
                             [False, False, False, True])

    def test_proposal_is_independent_of_audit_configuration(self):
        conf = self.mini/"formalizer.toml"
        conf.write_text(read_text(conf).replace("mock-auditor","mock-drafter"), encoding="utf-8")
        note = self.work/"input.md"
        note.write_text("practice_stuck", encoding="utf-8")
        args = [*self.args, "--input", note, "--out", self.work/"proposal.md"]
        self.cli("run_role", *args, "--role", "prover")
        self.assertIn("Nat.mul_comm", read_text(args[-1]))
        args[-1] = self.work/"audit.md"
        self.cli("run_role", *args, "--role", "auditor", expected=2)
        self.assertFalse(args[-1].exists())

    def test_unmeasured_review_needs_declared_contributors_for_independence(self):
        note = self.work/"input.md"
        note.write_text("practice_stuck", encoding="utf-8")
        args = [*self.args, "--no-ledger", "--input", note, "--model", "alternate"]
        self.cli("run_role", *args, "--role", "prover", "--out", self.work/"proposal.md")
        args.extend(["--role", "auditor"])
        first = self.work/"diagnostic.md"
        self.cli("run_role", *args, "--out", first)
        self.assertIn("independence: unknown", read_text(first))
        self.cli("run_role", *args, "--out", self.work/"overlap.md",
                 "--contributor-model", "alternate", expected=2)
        self.assertFalse(self.cfg.ledger_path.exists())

    def test_local_cards_and_setup_semantics(self):
        card = self.cfg.math_dir/"context.md"
        card.write_text("---\nkind: setting\n---\n## Assumptions\nNat\n## Construction\nA count.\n"
                        "## Lean\nCoverage: setting.\nA [module overview](../../lean/Blueprint/Triangular.lean)\n"
                        "- [Blueprint.tri](../../lean/Blueprint/Triangular.lean)\n", encoding="utf-8")
        self.cli("check_cards", *self.args, "--card", "context")
        brief = self.cli("card_brief", *self.args, "--card", "context")
        self.assertIn("A count.",brief.stdout)
        card.write_bytes(card.read_bytes().replace(b"A [module overview]",b"- [module overview]"))
        self.cli("check_cards", *self.args, "--card", "context", expected=1)
        self.cli("check_cards", *self.args, "--card", "unknown", expected=2)
        child = self.cfg.math_dir/"sub"
        child.mkdir()
        (child/"context.md").write_bytes(card.read_bytes())
        self.cli("check_cards", *self.args, "--card", "context", expected=2)
        self.cli("verify", *self.args, "--card", "context", expected=2)

    def test_local_definitions_and_scoped_instance(self):
        f = self.work/"Context.lean"
        f.write_text("def firstValue := 4\ndef total := firstValue\n"
                     "scoped instance pointed : Inhabited Nat := ⟨total⟩\n"
                     "theorem ok : total = 4 := by rfl\n"
                     "def unrelated := 2\n", encoding="utf-8")
        text = source_evidence(f, {"pointed","ok"}, None, strict=True)
        self.assertNotIn("Signatures not found", text)
        self.assertIn("firstValue := 4", text)
        self.assertNotIn("unrelated", text)
        self.assertNotIn("by rfl", text)


class RealLean(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.mini = self.copy_example(MINI)
        self.cfg = load_config(root_override=self.mini)
        lake = find_lake(self.cfg)
        if not lake or not lake.is_file():
            self.skipTest("Lake unavailable")
        self.args = ["--root", self.mini, "--lake", lake]

    def test_card_has_no_root_or_unrelated_build(self):
        (self.cfg.math_dir/"unrelated.md").write_text(
            "---\nkind: setting\n---\n## Lean\nCoverage: full.\n"
            "- [Blueprint.broken](../../lean/Blueprint/Broken.lean)\n", encoding="utf-8")
        (self.cfg.lean_dir/"Blueprint.lean").write_text("import Blueprint.Broken\n", encoding="utf-8")
        target = ["--card","triangular-bound"]
        self.cli("check_cards","--root",self.mini,*target)
        self.cli("check_cards","--root",self.mini,expected=1)
        r = self.cli("verify",*self.args,*target,"--strict")
        self.assertIn("Verified 1 linked declarations",r.stdout)
        self.assertIn("Blueprint.triangular_bound",r.stdout)
        self.assertNotIn("Blueprint.tri_zero'",r.stdout)
        self.assertFalse((self.cfg.lean_dir/".lake/build/lib/lean/Blueprint.olean").exists())
        self.cli("verify",*self.args,"--strict",expected=1)
        self.cli("verify",*self.args,*target,"--hooks",expected=2)
        self.cli("verify",*self.args,"--card","closed-form-input",
                 "--contract",self.mini/"contract.json",expected=2)
        path = self.cfg.lean_lib_dir/"TriangularBound.lean"
        path.write_text(read_text(path).replace("    omega","    sorry"), encoding="utf-8")
        self.cli("verify",*self.args,*target,expected=1)

    def test_snapshot_tracks_actual_imports_and_card(self):
        contract = self.mini/"contract.json"
        args = ["--contract",contract,"--contract-sha256",hashlib.sha256(contract.read_bytes()).hexdigest(),
                "--contract-report",self.work/"report.json"]
        self.cli("verify",*self.args,"--card","triangular-bound",*args)
        report=json.loads(read_text(args[-1]))
        self.assertEqual(report["verified_card"],"triangular-bound")
        self.assertEqual(set(report["project_sources"]),{
            "Blueprint/Triangular.lean","Blueprint/ClosedFormInput.lean","Blueprint/TriangularBound.lean"})
        def bundle(dest, expected):
            self.cli("audit_bundle",*self.args,"triangular-bound","--strict",*args,
                     "--out",self.work/dest,expected=expected)
            self.assertEqual((self.work/dest).exists(),expected==0)
        (self.cfg.lean_lib_dir/"Practice.lean").write_text("-- unused\n",encoding="utf-8")
        bundle("valid.md",0)
        card=self.cfg.math_dir/"triangular-bound.md"
        raw=card.read_bytes()
        card.write_bytes(raw.replace(b"conditional on",b"independent of"))
        bundle("drift.md",2)
        card.write_bytes(raw)
        dep=self.cfg.lean_lib_dir/"Triangular.lean"
        dep.write_bytes(dep.read_bytes()+b"\n-- changed\n")
        bundle("stale.md",2)

    def test_projection_and_long_definitions(self):
        card=self.cfg.math_dir/"closed-form-input.md"
        card.write_bytes(card.read_bytes()+b"\n- [Blueprint.ClosedFormInput.formula](../../lean/Blueprint/ClosedFormInput.lean)\n")
        path=self.cfg.lean_lib_dir/"ClosedFormInput.lean"
        path.write_text(read_text(path).replace("  formula :",
                        "".join(f"  field{i} : Nat\n" for i in range(40))+"  formula :")+
                        "\ndef unrelated : List Nat := [\n"+"  0,\n"*40+"  1]\n",encoding="utf-8")
        self.cli("verify",*self.args,"--card","closed-form-input","--strict")
        args=[*self.args,"closed-form-input","--strict"]
        out=self.work/"bundle.md"
        self.cli("audit_bundle",*args,"--max-def-lines","32","--out",out,expected=2)
        self.assertFalse(out.exists())
        self.cli("audit_bundle",*args,"--out",out)
        body=read_text(out)
        for text in ("field39", "formula :", "Blueprint.ClosedFormInput.formula"):
            self.assertIn(text,body)
        self.assertNotIn("unrelated",body)
        card.write_bytes(card.read_bytes().replace(b"Input.formula]",b"Input.bogus]"))
        self.cli("audit_bundle",*args,"--out",self.work/"bad.md",expected=2)

    def test_lean_counts_and_policy_before_write(self):
        f=self.work/"input.lean"
        args=[*self.args,"--file",f,"--write","--run-id"]
        def checks(case):
            return [row for row in load_ledger(self.mini/".formalizer/runs"/case/"ledger.jsonl")
                    if row["kind"]=="lean"]
        f.write_bytes(b"theorem ok : True := by trivial\n")
        self.cli("lean_worker",*args,"closed")
        self.assertEqual(len(checks("closed")),1)
        f.write_bytes(b"axiom forbidden : True\n")
        self.cli("lean_worker",*args,"blocked",expected=1)
        self.assertEqual(checks("blocked"),[])
        self.assertEqual(f.read_bytes(),b"axiom forbidden : True\n")
        f.write_bytes(b"theorem practice_stuck (a b : Nat) : a * b = b * a := by sorry\n")
        self.cli("lean_worker",*args,"retry","--n","1","--rounds","2",expected=1)
        rows=checks("retry")
        self.assertEqual(len(rows),3)
        self.assertEqual(len({r["stdin_sha256"] for r in rows}),3)
