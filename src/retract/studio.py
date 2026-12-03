"""Local-only challenge studio; every displayed result comes from the engine."""
import argparse
from dataclasses import asdict
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
from pathlib import Path
import secrets
from threading import RLock
from uuid import uuid4
from .causal_store import CausalStore
from .causal import ref
from .domain import Decision, Status, digest
from .recovery import Option
from .proof import verify_proof
from .bench import measure
from .mission import Mission

class Lab:
    def __init__(self, directory):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True)
        self.lock=RLock()
        self.store=None
        self.phase="empty"
        self.proof=None
        self.plan=None
        self.events=[]
        self.path=None
        self.mission=Mission(self.directory)

    def close(self):
        with self.lock:
            self.mission.close()
            if self.store is not None:
                self.store.close()
                self.store=None

    def _require(self, phase):
        if self.phase != phase:
            raise ValueError("operation requires phase "+phase)

    def _event(self, message):
        self.events.append({"revision":self.store.revision(),"message":message})

    def seed(self):
        if self.store is not None:
            self.store.close()
            self.store=None
        self.mission.reset_causal()
        self.phase="empty"
        self.path=self.directory/(uuid4().hex+".rl")
        self.store=CausalStore(self.path)
        self.proof=None
        self.plan=None
        self.events=[]
        self.affected=[]
        self.incident_statuses=None
        self.revoked_id=None
        self.stale=None
        self.committed=None
        self.tamper=None
        self.options=[]
        self.labels={}
        self.facts={}
        for key in ("primary approval","backup approval","liquidity available","reporting authorization"):
            fact=self.store.observe(key,True,expected_revision=self.store.revision())
            self.facts[key]=fact.id
            self.labels[fact.id]=key+" / v1"
        p,b,l,r=(self.facts[k] for k in self.facts)
        decisions=[
            Decision("risk review",((p,),)),
            Decision("payment authorization",((ref("risk review"),l),)),
            Decision("settlement",((ref("payment authorization"),),)),
            Decision("redundant audit",((p,),(b,))),
            Decision("daily reporting",((r,),)),
            Decision("liquidity reserve",((l,),)),
        ]
        for decision in decisions:
            self.store.register(decision,expected_revision=self.store.revision())
        self.payload={"simulated":True,"amount_minor":10000,"currency":"USD"}
        self.pending=self.store.certificate("settlement-001","settlement",self.payload)
        self.phase="seeded"
        self._event("Seeded six decisions and issued a pending settlement certificate")

    def revoke(self):
        self._require("seeded")
        p=self.facts["primary approval"]
        v=self.store.observe("primary approval",False,Status.INVALID,expected_revision=self.store.revision())
        self.labels[p]="primary approval / v1 (superseded)"
        self.labels[v.id]="primary approval / v2 (revoked)"
        self.affected=self.store.impacted(p)
        self.stale=self.store.execute(self.pending,self.payload)
        self.incident_statuses=self.store.snapshot().statuses()
        self.revoked_id=v.id
        self.phase="revoked"
        self._event("Approval revoked; stale action result: "+self.stale)

    def optimize(self):
        self._require("revoked")
        p,b,l=(self.facts[k] for k in ("primary approval","backup approval","liquidity available"))
        self.options=[Option("retain-revoked","risk review",((p,),),0),
                      Option("backup-review","risk review",((b,),),5),
                      Option("backup-plus-liquidity","risk review",((b,l),),12)]
        self.base_revision,self.plan=self.store.plan(["risk review"],self.options)
        self.phase="planned"
        self._event("Solver result: "+self.plan.status)

    def apply(self):
        self._require("planned")
        rev=self.store.apply(self.plan,self.options,expected_revision=self.base_revision)
        self.proof=self.store.recovery_proof(rev)
        self.phase="recovered"
        self._event("Recovery committed and evidence independently verified")

    def commit(self):
        self._require("recovered")
        cert=self.store.certificate("settlement-001","settlement",self.payload)
        self.committed=self.store.execute(cert,self.payload)
        self.phase="completed"
        self._event("Fresh simulated settlement: "+self.committed)

    def attack(self):
        if self.proof is None:
            raise ValueError("no recovery proof yet")
        modified=deepcopy(self.proof)
        modified["body"]["plan"]["cost"]+=1
        modified["digest"]=digest(modified["body"])
        self.tamper=verify_proof(modified)
        self._event("Tampered proof with recomputed digest: "+("ACCEPTED" if self.tamper else "REJECTED"))

    def state(self):
        with self.lock:
            if self.store is None or self.phase=="empty":
                return {"phase":"empty","nodes":[],"edges":[],"events":[],"mission":self.mission.state(self)}
            graph=self.store.snapshot()
            statuses=graph.statuses()
            nodes=[{"id":key,"label":self.labels.get(key,key),"kind":"evidence","status":value} for key,value in sorted(graph.facts.items())]
            edges=[]
            for key,groups in sorted(graph.groups.items()):
                nodes.append({"id":ref(key),"label":key,"kind":"decision","status":statuses[key]})
                for i,group in enumerate(groups):
                    # Internal graph node IDs are distinct from logical decision IDs.
                    gid="group:"+digest([key,i])
                    nodes.append({"id":gid,"label":"AND "+str(i+1),"kind":"justification","status":None})
                    edges.append({"source":gid,"target":ref(key)})
                    edges.extend({"source":dep,"target":gid} for dep in group)
            # Compact view is a real path through the native justification graph.
            chain=("risk review","payment authorization","settlement")
            primary,backup=(self.facts[k] for k in ("primary approval","backup approval"))
            upstream={v for group in graph.groups[chain[0]] for v in group}
            focus_fact=backup if backup in upstream else primary
            focus=[]
            if focus_fact in upstream and all(any(ref(a) in group for group in graph.groups[b]) for a,b in zip(chain,chain[1:])):
                focus=[{"name":"Backup approval" if focus_fact==backup else "Primary approval","status":"REVOKED" if focus_fact==primary and self.revoked_id is not None and graph.facts[focus_fact]==Status.INVALID else graph.facts[focus_fact]}]
                focus.extend({"name":key,"status":statuses[key]} for key in chain)
            return {"phase":self.phase,"revision":self.store.revision(),"nodes":nodes,"edges":edges,
                    "statuses":statuses,"affected":self.affected,"stale_action":self.stale,
                    "focus_path":focus,"incident_statuses":self.incident_statuses,"revoked_id":self.revoked_id,"revoked_original_id":self.facts["primary approval"],
                    "store_path":str(self.path.resolve()),
                    "fresh_action":self.committed,"plan":asdict(self.plan) if self.plan else None,
                    "catalog":[asdict(o) for o in self.options],"proof_digest":self.proof["digest"] if self.proof else None,
                    "verified":verify_proof(self.proof) if self.proof else None,
                    "tampered_verified":self.tamper,"events":list(self.events),"mission":self.mission.state(self)}

    def command(self, name):
        with self.lock:
            methods={"seed":self.seed,"revoke":self.revoke,"plan":self.optimize,"apply":self.apply,"commit":self.commit,"tamper":self.attack}
            if name in methods:
                methods[name]()
            else:
                self.mission.command(self,name)
            return self.state()

def handler_for(lab, token):
    class Handler(BaseHTTPRequestHandler):
        def _local(self):
            return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}")
        def _send(self,data,content_type="application/json; charset=utf-8",status=200,extra=None):
            if not isinstance(data,bytes):
                data=json.dumps(data,sort_keys=True).encode()
            self.send_response(status)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            if extra:
                for k,v in extra.items(): self.send_header(k,v)
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if not self._local():
                return self._send({"error":"local host only"},status=403)
            try:
                assets={"/":("index.html","text/html; charset=utf-8"),"/studio.js":("studio.js","text/javascript; charset=utf-8"),"/studio.css":("studio.css","text/css; charset=utf-8"),"/mission.js":("mission.js","text/javascript; charset=utf-8")}
                if self.path in assets:
                    filename,mime=assets[self.path]
                    return self._send(files("retract").joinpath("web",filename).read_bytes(),mime)
                if self.path=="/api/state":
                    return self._send({"token":token,"state":lab.state()})
                if self.path.startswith("/api/history/"):
                    raw=self.path.rsplit("/",1)[-1]
                    if not raw.isascii() or not raw.isdecimal() or len(raw)>8:
                        return self._send({"error":"invalid revision"},status=400)
                    with lab.lock:
                        try:
                            return self._send(lab.mission.inspect(lab,int(raw)))
                        except ValueError as exc:
                            return self._send({"error":str(exc)},status=409)
                if self.path=="/api/proof":
                    with lab.lock:
                        if lab.proof is None:
                            return self._send({"error":"no proof"},status=404)
                        return self._send(lab.proof,extra={"Content-Disposition":"attachment; filename=retract-proof.json"})
                return self._send({"error":"not found"},status=404)
            except Exception as exc:
                return self._send({"error":str(exc)},status=500)
        def do_POST(self):
            if not self._local() or not secrets.compare_digest(self.headers.get("X-Retract-Token",""),token):
                return self._send({"error":"local token required"},status=403)
            if self.headers.get("Content-Length","0")!="0":
                return self._send({"error":"unexpected request body"},status=400)
            try:
                if self.path=="/api/bench":
                    results=[measure(size,42,dense) for size in (100,1000,10000) for dense in (False,True)]
                    return self._send({"measurements":results,"scope":"algorithm only; excludes Relate I/O"})
                if self.path.startswith("/api/command/"):
                    return self._send(lab.command(self.path.rsplit("/",1)[-1]))
                return self._send({"error":"not found"},status=404)
            except ValueError as exc:
                return self._send({"error":str(exc)},status=409)
            except Exception as exc:
                return self._send({"error":str(exc)},status=500)
    return Handler

def main():
    p=argparse.ArgumentParser(description="RETRACT local challenge studio")
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--data",default=".retract-lab")
    args=p.parse_args()
    from .config import load_local_env
    try:
        load_local_env()
    except ValueError as exc:
        p.error(str(exc))
    lab=Lab(args.data)
    try:
        lab.command("seed")
        with ThreadingHTTPServer(("127.0.0.1",args.port),handler_for(lab,secrets.token_urlsafe(32))) as server:
            print(f"RETRACT Studio: http://127.0.0.1:{server.server_port}",flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        lab.close()

if __name__=="__main__":
    main()
