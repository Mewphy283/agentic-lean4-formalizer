"""Deterministic OpenAI-compatible local mock for keyless testing."""
from __future__ import annotations
import argparse
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
if __package__:
    from ._common import utf8_stdout
else:
    from _common import utf8_stdout

FENCE=chr(96)*3

def mock_response(prompt):
    lower=prompt.lower()
    if "auditor review" in lower or "## audit instructions" in lower:
        findings=[]
        # Fixed regression fixtures, not a semantic auditor. Only the card
        # IDs in the supplied bundle are used; the private scoring sidecar
        # and human answer key are never read by the mock backend.
        demo_defects = {
            "vacuous-structure": "vacuity: contradictory input fields make the hypothesis unsatisfiable",
            "smuggled-assumption": "smuggled assumption: the conclusion is an input field and the proof a projection",
            "quantifier-swap": "quantifier swap: a pointwise witness replaces the uniform bound",
            "strictness-drift": "strictness drift: the strict inequality is weakened to a non-strict inequality",
            "input-scope-drift": "input scope drift: the positive-input premise is omitted from the explicit input",
            "missing-naturality": "missing naturality: NatMap has only component maps, so the input and inverse need not be natural; add the naturality field and prove it for identity, composition and invMap using the naturality of the input",
        }
        for match in re.finditer(r"(?im)^## Card:\s*([^\s]+)(.*)$",prompt):
            name=match[1]
            end=prompt.find("\n## Card:",match.end())
            block=prompt[match.end():end if end!=-1 else len(prompt)]
            defect=demo_defects.get(name)
            if defect is None and ("canary" in name.lower() or "audit-demo" in name.lower() or
                    re.search(r"\bFalse\s*→|\bFalse\s*->|\bTrue\s*:=|\[TRUNCATED",block)):
                defect="vacuity: vacuous hypothesis, unsatisfiable assumption, or weakened statement/conclusion; missing quantifier; definition mismatch; truncated evidence"
            if defect:
                needs_change=(name in {"quantifier-swap", "strictness-drift"} or
                              bool(re.search(r"(?im)changes_statement:\s*true|statement must change",block)))
                findings.append(dict(card=name,verdict="needs-human" if needs_change else "CRITICAL",
                                     defect=defect,changes_statement=needs_change))
        verdict="needs-human" if any(f["changes_statement"] for f in findings) else ("CRITICAL" if findings else "PASS")
        return ("# Audit report\n\n"+("The evidence contains potential defects." if findings else "No mock defects identified.")+
                "\n\n"+FENCE+"json\n"+json.dumps(dict(verdict=verdict,findings=findings),indent=2)+"\n"+FENCE)
    if "mode: draft" in lower:
        match=re.search(r"(?m)^\s*(?:theorem|lemma)\s+[\w.']+[^\n]*:\s*[^\n]+",prompt)
        if match:
            line=match[0].strip().split(":=",1)[0].rstrip()
            body=line+" := by\n  "+("simp" if "add_zero_test" in line else "sorry")+"\n"
        else:
            body="theorem add_zero_test (n : Nat) : n + 0 = n := by\n  simp\n"
        prefix="module\n\npublic import Lean\n\n@[expose] public section\n\n" if "module system: true" in lower else "import Lean\n\n"
        return FENCE+"lean\n"+prefix+body+FENCE
    if "proof escalation" in lower and "practice_stuck" in lower:
        return "exact Nat.mul_comm a b"
    if "mode: fill" in lower and re.search(r"(?im)^target:\s*practice_stuck\s*$", prompt):
        # Deliberately non-solving candidate: exercises bounded retry and
        # handoff rather than letting the drafter solve the escalation fixture.
        return "rfl"
    if "mode: fill" in lower and re.search(r"(?im)^target:\s*practice_arithmetic\s*$", prompt):
        return "omega"
    if "target:" in lower:
        target=re.search(r"(?im)^target:\s*([^\n]+)",prompt)
        name=target[1].lower() if target else ""
        if any(word in name for word in ("stuck","escalat","hard","fail","unsolved")):
            return ""
    if "add_zero_test" in lower:
        return "simp"
    return "simp"

def usage_for(prompt,response):
    a=max(1,len(prompt.encode("utf-8"))//4)
    b=max(0,len(response.encode("utf-8"))//4)
    return {"prompt_tokens":a,"completion_tokens":b,"total_tokens":a+b}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        if self.path.rstrip("/")!="/v1/chat/completions":
            self.send_error(404)
            return
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=4_000_000:
                self.send_error(400)
                return
            data=json.loads(self.rfile.read(length))
            prompt="\n".join(str(m.get("content","")) for m in data["messages"])
            answer=mock_response(prompt)
        except (ValueError,TypeError,KeyError):
            self.send_error(400)
            return
        usage=usage_for(prompt,answer)
        base={"id":"chatcmpl-mock","model":data.get("model","mock"),"created":0}
        if data.get("stream",False):
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream")
            self.end_headers()
            def event(value):
                self.wfile.write(("data: "+json.dumps(value)+"\n\n").encode("utf-8"))
            for i in range(0,len(answer),32):
                event(dict(base,object="chat.completion.chunk",choices=[{"index":0,"delta":{"content":answer[i:i+32]},"finish_reason":None}]))
            event(dict(base,object="chat.completion.chunk",choices=[{"index":0,"delta":{},"finish_reason":"stop"}]))
            event(dict(base,object="chat.completion.chunk",choices=[],usage=usage))
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            payload=dict(base,object="chat.completion",choices=[{"index":0,"message":{"role":"assistant","content":answer},"finish_reason":"stop"}],usage=usage)
            raw=json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

class MockLLMServer:
    def __init__(self,host="127.0.0.1",port=0):
        self.host=host
        self.port=port
        self.server=None
        self.thread=None

    def __enter__(self):
        self.server=ThreadingHTTPServer((self.host,self.port),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        return f"http://{self.host}:{self.server.server_port}/v1"

    def __exit__(self,*exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

def main():
    utf8_stdout()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--host",default="127.0.0.1")
    p.add_argument("--port",type=int,default=8765)
    a=p.parse_args()
    with ThreadingHTTPServer((a.host,a.port),Handler) as server:
        print(f"http://{a.host}:{server.server_port}/v1",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

if __name__=="__main__":
    main()
