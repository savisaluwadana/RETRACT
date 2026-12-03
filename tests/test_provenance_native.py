import asyncio
import json
import pytest
from retract.sdk import RetractClient
from retract.middleware import Middleware,ReadResult
from retract.provenance import decision_key,restore
from retract.events import ContractError,event,hash_json,canonical_bytes
from retract.history import replay
from retract.domain import Status
from retract.recovery import Option

INTENT={"simulated":True,"action":"order"}

def capture(m,sid,did,uri="tool://supplier",version="1",value=None,tier="native"):
    with m.scope(sid) as s:
        v=s.read(lambda:ReadResult(uri,{"approved":True} if value is None else value,version,tier))
        s.record(did,action_intent=INTENT,output=v)
    return v

def test_adapter_free_replay_certificate_and_native_history(tmp_path):
    with RetractClient(tmp_path/"adapter.rl") as c:
        m=Middleware(c)
        capture(m,"s1","d1")
        capture(m,"s2","d2",uri="tool://inventory")
        a=m.authorize("d1","order1",INTENT,revision_token=c.revision)
        assert a["outcome"]=="AUTHORIZED"
        assert m.execute(a,INTENT)=="COMMITTED"
        original=c.history()
        assert c.verify_history()["revision"]==c.revision
        with RetractClient(tmp_path/"direct.rl") as direct:
            for entry in original:
                if entry["body"]["kind"]=="provenance":
                    payload=entry["body"]["payload"]
                    result=direct.ingest_event(canonical_bytes(payload["event"]),expected_revision=direct.revision)
                    assert result==payload["result"]
                    if result.get("outcome")=="AUTHORIZED":
                        from retract.certificates import Certificate
                        assert direct.execute(Certificate(**result["certificate"]),INTENT)=="COMMITTED"
            assert direct.history()==original
            assert direct.statuses()==c.statuses()
        assert replay(original,tmp_path/"replay.rl")["statuses"]==c.statuses()

def test_selective_correction_and_stale_cert(tmp_path):
    with RetractClient(tmp_path/"local.rl") as c:
        m=Middleware(c)
        capture(m,"s1","d1")
        capture(m,"s2","d2",uri="tool://inventory")
        a=m.authorize("d1","order1",INTENT,revision_token=c.revision)
        fp=m.resource_fingerprint("tool://supplier")
        m.correct(ReadResult("tool://supplier",{"approved":False},"2"),previous_fingerprint=fp)
        assert m.execute(a,INTENT)=="BLOCKED"
        assert c.statuses()=={decision_key("d1"):Status.INVALID,decision_key("d2"):Status.VALID}
        assert m.authorize("d1","order2",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        assert m.authorize("d2","stock",INTENT,revision_token=c.revision)["outcome"]=="AUTHORIZED"
        with pytest.raises(ContractError):
            m.correct(ReadResult("tool://supplier",{"approved":True},"3"),previous_fingerprint=fp)

def test_aborted_and_open_scopes_never_authorize(tmp_path):
    with RetractClient(tmp_path/"abort.rl") as c:
        m=Middleware(c)
        with pytest.raises(RuntimeError,match="failure"):
            with m.scope("aborted") as s:
                s.observe(ReadResult("tool://supplier",True,"1"))
                s.record("d",action_intent=INTENT,output=True)
                raise RuntimeError("failure")
        assert restore(c.history()).scopes["aborted"]["status"]=="aborted"
        assert decision_key("d") not in c.statuses()
        assert m.authorize("d","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        with m.scope("live") as s:
            s.observe(ReadResult("tool://supplier",True,"1"))
            s.record("d2",action_intent=INTENT,output=True)
            assert m.authorize("d2","a2",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        assert m.authorize("d2","a3",INTENT,revision_token=c.revision)["outcome"]=="AUTHORIZED"

def test_stale_scope_close_aborts(tmp_path):
    with RetractClient(tmp_path/"stale.rl") as c:
        m=Middleware(c)
        with pytest.raises(ContractError,match="stale scoped read"):
            with m.scope("s") as s:
                s.observe(ReadResult("tool://supplier",True,"1"))
                m.correct(ReadResult("tool://supplier",False,"2"),previous_fingerprint=m.resource_fingerprint("tool://supplier"))
                s.record("d",action_intent=INTENT,output=True)
        assert restore(c.history()).scopes["s"]["status"]=="aborted"
        assert not c.statuses()

def test_nested_output_identity_and_validity(tmp_path):
    with RetractClient(tmp_path/"nested.rl") as c:
        m=Middleware(c)
        with m.scope("parent") as p:
            child=capture(m,"child","child-decision")
            assert p.consume("child-decision",child)==child
            p.record("parent-decision",action_intent=INTENT,output={"ok":True})
        state=restore(c.history())
        parent=state.scopes["parent"]
        assert len(parent["reads"])==1
        assert state.observations[parent["reads"][0]]["resource"]["identity"]["resource_uri"]=="decision://child-decision"
        assert state.scopes["child"]["parent"]=="parent"
        assert c.statuses()[decision_key("parent-decision")]==Status.VALID
        m.correct(ReadResult("tool://supplier",False,"2"),previous_fingerprint=m.resource_fingerprint("tool://supplier"))
        assert c.statuses()[decision_key("parent-decision")]==Status.INVALID
        assert m.authorize("parent-decision","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        with pytest.raises(ContractError,match="identity mismatch"):
            with m.scope("bad") as s:
                s.consume("child-decision",{"approved":False})

def test_async_scope_isolation_and_inherited_context(tmp_path):
    with RetractClient(tmp_path/"async.rl") as c:
        m=Middleware(c)
        async def main():
            with m.scope("outer") as outer:
                outer.observe(ReadResult("tool://outer",True,"1"))
                async def worker(i):
                    with pytest.raises(ContractError):
                        outer.observe(ReadResult("tool://cross",True,"1"))
                    with m.scope("s"+str(i)) as s:
                        async def tool():
                            await asyncio.sleep(0)
                            return ReadResult("tool://r"+str(i),i,"1")
                        v=await s.aread(tool)
                        s.record("d"+str(i),action_intent=INTENT,output=v)
                await asyncio.gather(worker(1),worker(2))
                outer.record("outer-d",action_intent=INTENT,output=True)
        asyncio.run(main())
        state=restore(c.history())
        for sid,uri in [("outer","tool://outer"),("s1","tool://r1"),("s2","tool://r2")]:
            assert len(state.scopes[sid]["reads"])==1
            oid=state.scopes[sid]["reads"][0]
            assert state.observations[oid]["resource"]["identity"]["resource_uri"]==uri

def test_opaque_and_query_fail_closed(tmp_path):
    with RetractClient(tmp_path/"opaque.rl") as c:
        m=Middleware(c)
        capture(m,"s1","d1",uri="tool://opaque",version=None,tier="unverifiable")
        with m.scope("s2") as s:
            s.observe(ReadResult("tool://query",[], "v1",query_signature=hash_json({"region":"EU"})))
            s.record("d2",action_intent=INTENT,output=[])
        for d in ("d1","d2"):
            assert c.statuses()[decision_key(d)]==Status.UNKNOWN
            assert m.authorize(d,"a"+d,INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"

def test_direct_event_rejects_partial_readset_and_rolls_back(tmp_path):
    with RetractClient(tmp_path/"invalid.rl") as c:
        store=c._store
        def send(e): return store.provenance_event(e,expected_revision=c.revision)
        send(event("ScopeOpened","e1",scope_id="s",parent_scope_id=None))
        for i in (1,2):
            send(event("ResourceObserved","e"+str(i+1),scope_id="s",observation_id="o"+str(i),resource_uri="tool://r"+str(i),version_token="1",content_hash=hash_json(i),trust_tier="native",query_signature=None,revalidation=None))
        before=c.history()
        with pytest.raises(ContractError,match="complete scoped"):
            send(event("DecisionRecorded","e4",scope_id="s",decision_id="d",action_intent=INTENT,output_hash=hash_json(True),dependencies=[{"observation_id":"o1","guards":[]}]))
        assert c.history()==before
        with pytest.raises(ContractError,match="duplicate event"):
            send(event("ScopeOpened","e1",scope_id="other",parent_scope_id=None))
        assert c.history()==before

def test_reopened_unfinished_scope_and_native_version_reuse(tmp_path):
    path=tmp_path/"crash.rl"
    with RetractClient(path) as c:
        c._store.provenance_event(event("ScopeOpened","e1",scope_id="open",parent_scope_id=None),expected_revision=0)
    with RetractClient(path) as c:
        m=Middleware(c)
        assert restore(c.history()).scopes["open"]["status"]=="open"
        assert m.authorize("missing","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        capture(m,"s","d")
        with pytest.raises(ContractError,match="native version reused"):
            m.correct(ReadResult("tool://supplier",False,"1"),previous_fingerprint=m.resource_fingerprint("tool://supplier"))

def test_bound_intent_and_revision(tmp_path):
    with RetractClient(tmp_path/"intent.rl") as c:
        m=Middleware(c); capture(m,"s","d")
        stale=c.revision
        capture(m,"s2","d2",uri="tool://inventory")
        assert m.authorize("d","a",INTENT,revision_token=stale)["outcome"]=="BLOCKED"
        assert m.authorize("d","a",{"simulated":True,"action":"different"},revision_token=c.revision)["outcome"]=="BLOCKED"
        a=m.authorize("d","a",INTENT,revision_token=c.revision)
        assert m.execute(a,{"simulated":True,"action":"different"})=="BLOCKED"
        assert m.execute(a,INTENT)=="COMMITTED"

def test_recovery_proof_equivalence_for_native_graph(tmp_path):
    # The existing graph proof remains deterministic; provenance guard proof
    # semantics are reserved for later milestones.
    proof=[]
    with RetractClient(tmp_path/"source.rl") as c:
        m=Middleware(c)
        capture(m,"s","d")
        m.correct(ReadResult("tool://supplier",False,"2"),previous_fingerprint=m.resource_fingerprint("tool://supplier"))
        history=c.history()
        replay(history,tmp_path/"second.rl")
        from retract.provenance import resource_key
        for path in (tmp_path/"second.rl",):
            for client in (c,RetractClient(path)):
                try:
                    replacement=client.current(resource_key("tool://supplier"))
                    plan=client.plan([decision_key("d")],[Option("repair",decision_key("d"),((replacement.id,),),5)])
                    rev=client.apply(plan)
                    proof.append(client.proof(rev))
                finally:
                    if client is not c: client.close()
        assert proof[0]==proof[1]
        # A manually altered recovery graph is not accepted as a scoped
        # authorization until provenance-aware recovery is implemented.
        assert m.authorize("d","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"


def test_snapshot_reserved_and_caught_tool_failure(tmp_path):
    with RetractClient(tmp_path/"reserved.rl") as c:
        m=Middleware(c)
        with m.scope("snap") as s:
            s.observe(ReadResult("tool://snapshot",{"x":1},trust_tier="snapshot",revalidation={"tool_name":"lookup","canonical_args":{},"idempotent_read_only":True}))
            s.record("snapshot",action_intent=INTENT,output=True)
        assert c.statuses()[decision_key("snapshot")]==Status.UNKNOWN
        assert m.authorize("snapshot","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        with pytest.raises(ContractError,match="scope must abort"):
            with m.scope("caught") as s:
                s.observe(ReadResult("tool://first",True,"1"))
                def bad():
                    raise RuntimeError("tool error")
                with pytest.raises(RuntimeError):
                    s.read(bad)
        assert restore(c.history()).scopes["caught"]["status"]=="aborted"
