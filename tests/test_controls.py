"""Offline controls for provenance, independent review and metering."""
import io
import json
from types import SimpleNamespace
from unittest.mock import patch
from support import MINI, WorkspaceTest
from scripts import lean_worker as worker
from scripts._attempts import Attempts, fingerprint
from scripts._common import load_config, read_text, load_ledger
from scripts._observations import counts
from scripts._pricing import costs
from scripts.coverage_audit import unique_run_events


class AttemptTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.cfg=load_config(root_override=MINI)
        self.dir=self.work/"private"
        self.file=self.work/"stuck.md"
        self.args=SimpleNamespace(max_calls=4, max_sources=3, time_budget=None, role="drafter",
                                  n=3,rounds=3,no_prescreen=True,export_stuck=self.file,evidence_dir=self.dir)
        self.args.trace=Attempts(self.args,"worker","demo")

    def test_pair_selected_source_retry_and_duplicate(self):
        prompts=[]
        def call(prompt,**kw):
            prompts.append((prompt,kw))
            if kw["attempt"]==1:
                return ["exact one","exact two","exact one"][kw["candidate"]-1],{}
            return "exact three",{}
        def check(code,*args):
            if "sorry" in code:
                return True,"",""
            return False,"issue "+code.split()[-1],"native "+code.split()[-1]
        src="theorem demo : True := by sorry\n"
        with patch.object(worker,"local_check",side_effect=check),patch.object(worker,"prescreen_and_goal",return_value=(None,"goal")):
            new,ok=worker.fill(self.args,self.cfg,None,call,lambda *a,**k:None,src,"")
        self.assertFalse(ok)
        self.assertEqual(new,src)
        self.assertEqual(len(prompts),4)
        last,kw=prompts[-1]
        self.assertIn("exact two",last)
        self.assertIn("issue two",last)
        self.assertNotIn("issue one",last)
        rows={d.stem:json.loads(read_text(d)) for d in self.dir.glob("*.json")}
        self.assertEqual(len(rows),4)
        self.assertEqual(sum(bool(r["duplicate_of"]) for r in rows.values()),1)
        parent = rows[kw["retry_of"]]
        retry = rows[kw["event_id"]]
        self.assertEqual(parent["diagnostic"],"native two")
        self.assertEqual(retry["parent_sha256"],parent["source_sha256"])
        self.assertIn("+  exact three",retry["diff"])
        for d in self.dir.glob("*.lean"):
            self.assertEqual(fingerprint(read_text(d)),d.stem)
        self.assertIn("exact three",read_text(self.file))
        self.assertIn("Budget exhausted",read_text(self.file))
        self.assertEqual(len(self.args.trace.sources),3)

    def test_invalid_input_and_stale_handoff(self):
        with patch.object(worker,"local_check",return_value=(False,"error here","raw")):
            _,ok=worker.fill(self.args,self.cfg,None,None,None,"broken","")
        self.assertFalse(ok)
        self.assertIn("error here",read_text(self.file))
        with self.assertRaisesRegex(ValueError,"fresh"):
            Attempts(self.args,"editor",None)

    def test_timeout_and_no_ledger_payload(self):
        path=self.work/"attempt.lean"
        path.write_text("theorem t : True := by sorry", encoding="utf-8")
        args=["worker", "--root",str(self.work),"--run-id","run","--file",str(path),
              "--evidence-dir",str(self.work/"timeout"),"--export-stuck",str(self.file),"--max-calls","1"]
        with (patch("sys.argv",args),patch.object(worker,"utf8_stdout"),patch("sys.stdout",new_callable=io.StringIO),
              patch.object(worker,"find_lake",return_value="lake"),patch.object(worker,"local_check",return_value=(True,"","")),
              patch.object(worker,"prescreen_and_goal",return_value=(None,"goal")),patch("scripts._common._dispatch",side_effect=TimeoutError)):
            self.assertEqual(worker.main(),1)
        path=load_config(root_override=self.work,run_id="run").ledger_path
        call=next(r for r in load_ledger(path) if r["kind"]=="call")
        detail=json.loads(read_text(self.work/"timeout"/(call["event_id"]+".json")))
        self.assertEqual(detail["status"],"timeout")
        self.assertIsNone(detail["source_sha256"])
        self.assertNotIn("theorem",read_text(path))
        self.assertIn("timeout",read_text(self.file))

    def test_distinct_and_time_caps(self):
        trace=self.args.trace
        trace.max_sources=1
        self.assertEqual(len(trace.reserve(4)),1)
        trace.save("one","draft",None,"source")
        self.assertEqual(trace.reserve(1),[])
        trace.max_sources=None
        trace.deadline=-1
        self.assertEqual(trace.reserve(1),[])


class AuditAndPriceTests(WorkspaceTest):
    def setUp(self):
        super().setUp()
        self.mini=self.copy_example(MINI)
        self.book=json.loads(read_text(MINI/"prices.json"))
        self.args=["--root",self.mini,"--run-id","case"]
        self.path=load_config(root_override=self.mini,run_id="case").ledger_path

    def test_cli_review_directory_and_read_only(self):
        import sys
        out=self.work/"result.md"
        packet=self.work/"review.md"
        packet.write_text("Statement only",encoding="utf-8")
        directory=self.work/"empty"
        directory.mkdir()
        args=["--root",self.mini,"--role","auditor","--backend","cli","--input",packet,
              "--out",out,"--audit-workdir"]
        result='```json\n{"verdict":"PASS","findings":[]}\n```'
        code=f"from pathlib import Path; assert not list(Path.cwd().iterdir()); print({result!r})"
        config=self.mini/"formalizer.toml"
        cfg=read_text(config)
        for extra in (["--sandbox=workspace-write"],["resume"],["--cd",str(self.mini)],[]):
            argv=json.dumps([sys.executable,"-c",code,"--read-only",*extra])
            config.write_text(cfg+"\nargv = "+argv+"\n",encoding="utf-8")
            self.cli("run_role",*args,directory,expected=2 if extra else 0)
        self.assertIn("permissions_verified: unknown",read_text(out))
        self.assertFalse(list(directory.iterdir()))

    def test_editor_and_effective_model_conflicts(self):
        packet=self.work/"note.md"
        packet.write_text("Statement only", encoding="utf-8")
        out=self.work/"audit.md"
        audit=[*self.args,"--role","auditor","--input",packet,"--out",out]
        self.cli("run_role",*audit,"--contributor-model","mock-auditor",expected=2)
        self.cli("run_role",*self.args,"--record-only","--role","orchestrator","--event","revision",
                 "--event-id","edit","--model","editor","--target","main","--evidence","change",
                 "--stage","fix","--outcome","updated")
        self.cli("run_role",*audit,"--model","editor",expected=2)
        self.cli("run_role",*self.args,"--record-only","--role","prover","--event-id","call",
                 "--model","override","--tokens",10)
        self.cli("run_role",*audit,"--model","override",expected=2)
        self.assertFalse(out.exists())
        self.cli("run_role",*audit,"--regression","--same-provider","yes")
        self.assertIn("same_provider: yes",read_text(out))
        metrics=json.loads(self.cli("coverage_audit",*self.args,"--ledger","--json").stdout)
        self.assertEqual(sum(metrics["audit"]["verdicts"].values()),0)
        self.assertEqual(sum(metrics["audit"]["regressions"].values()),1)

    def test_prices_cli_and_idempotent_import(self):
        args=[*self.args,"--record-only","--role","prover","--model","sample","--event-id","e",
              "--prompt-tokens",1000,"--cached-tokens",200,"--cache-write-tokens",100,
              "--ttl-30m-tokens",40,"--ttl-12h-tokens",60,"--completion-tokens",300,"--reasoning-tokens",150]
        for _ in range(2):
            self.cli("run_role",*args)
        self.assertEqual(len(load_ledger(self.path)),1)
        query=[*self.args,"--ledger","--prices",MINI/"prices.json","--json"]
        result=json.loads(self.cli("coverage_audit",*query).stdout)
        self.assertEqual(result["costs"]["api_equivalent"],"0.00426")
        self.assertIsNone(result["costs"]["metered_paid"])
        self.assertEqual(result["observations"]["usage"]["cache_writes"]["cache_write_tokens"]["visible"],100)
        self.cli("run_role",*self.args,"--record-only","--role","prover","--model","sample",
                 "--event-id","lost","--outcome","timeout")
        result=json.loads(self.cli("coverage_audit",*query).stdout)
        self.assertIsNone(result["costs"]["api_equivalent"])
        self.assertEqual(result["costs"]["subtotal"],"0.00426")
        self.assertEqual(len(result["costs"]["missing"]),1)

    def test_threshold_inclusive_and_unknown(self):
        usage=counts(dict(input_tokens=1001,output_tokens=10,output_tokens_details={"reasoning_tokens":9},
                          input_tokens_details={"cached_tokens":1,"cache_write_tokens":0}))
        row=dict(kind="call",run_id="r",event_id="id",model="sample",**usage)
        self.assertEqual(row["reasoning_tokens"],9)
        self.assertEqual(costs(unique_run_events([row,row]),self.book)["api_equivalent"],"0.0041604")
        for change in (dict(cached_tokens=None), dict(cache_write_tokens=None),dict(cached_tokens=1002),
                       dict(ttl_12h_tokens=4),dict(usage_status="partial"),dict(kind="host"),dict(server_model="unknown")):
            self.assertIsNone(costs([dict(row,**change)],self.book)["api_equivalent"])
        book=dict(self.book,subscription=dict(run_id="r",amount="15",currency="USD",scope="shared month",evidence="invoice"))
        self.assertEqual(costs([row],book)["subscription"]["amount"],"15")
        with self.assertRaises(ValueError):
            costs([row],dict(book,metered_paid=dict(book["subscription"],amount="NaN")))
