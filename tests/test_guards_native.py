import pytest
from retract.sdk import RetractClient
from retract.middleware import Middleware,ReadResult
from retract.provenance import decision_key,restore
from retract.events import ContractError
from retract.history import replay
from retract.domain import Status

INTENT={"simulated":True,"action":"order"}
URI="tool://supplier"
def guard(path,expected):
    return {"guard_version":"1.0","type":"equals","path":path,"expected":expected}

def capture(m,sid,did,*,path="$.status",expected="APPROVED",extra=False):
    with m.scope(sid) as s:
        obs=s.read_ref(lambda:ReadResult(URI,{"status":"APPROVED","credit":"42.50","address":"old"},"1",capture_content=True))
        s.guard(obs,guard(path,expected))
        if extra:
            s.read(lambda:ReadResult(URI,obs.value,"1"))
        s.record(did,action_intent=INTENT,output=obs.value)
    return obs

def correction(m,value,version,capture=True):
    return m.correct(ReadResult(URI,value,version,capture_content=capture),previous_fingerprint=m.resource_fingerprint(URI))

def test_selective_edge_rebinding_and_certificate_refresh(tmp_path):
    with RetractClient(tmp_path/"guarded.rl") as c:
        m=Middleware(c)
        capture(m,"s1","approval")
        capture(m,"s2","credit",path="$.credit",expected="42.50")
        capture(m,"s3","both",extra=True)
        a=m.authorize("approval","old",INTENT,revision_token=c.revision)
        r=correction(m,{"status":"APPROVED","credit":"50.00","address":"new"},"2")
        assert {e["decision_id"]:e["outcome"] for e in r["guard_evaluations"]}=={"approval":"PRESERVED","credit":"INVALIDATED","both":"PRESERVED"}
        assert c.statuses()=={decision_key("approval"):Status.VALID,decision_key("credit"):Status.INVALID,decision_key("both"):Status.INVALID}
        assert m.execute(a,INTENT)=="BLOCKED"
        fresh=m.authorize("approval","new",INTENT,revision_token=c.revision)
        assert fresh["outcome"]=="AUTHORIZED"
        assert m.execute(fresh,INTENT)=="COMMITTED"
        assert replay(c.history(),tmp_path/"replay.rl")["statuses"]==c.statuses()
        with RetractClient(tmp_path/"replay.rl") as d:
            assert c.history()==d.history()

@pytest.mark.parametrize("value,capture_content",[({"address":"new"},True),({"status":None},True),({"status":True},True),({"status":"APPROVED"},False)])
def test_fault_invalidates_and_never_resurrects(tmp_path,value,capture_content):
    with RetractClient(tmp_path/"fault.rl") as c:
        m=Middleware(c);capture(m,"s","d")
        r=correction(m,value,"2",capture_content)
        assert r["guard_evaluations"][0]["outcome"]=="INVALIDATED"
        assert c.statuses()[decision_key("d")]==Status.INVALID
        correction(m,{"status":"APPROVED"},"3")
        assert c.statuses()[decision_key("d")]==Status.INVALID
        assert m.authorize("d","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"

def test_nested_invalid_child_blocks_parent_even_with_unchanged_output(tmp_path):
    with RetractClient(tmp_path/"nested.rl") as c:
        m=Middleware(c)
        with m.scope("p") as parent:
            child=capture(m,"s","child")
            parent.consume("child",child.value)
            parent.record("parent",action_intent=INTENT,output=True)
        correction(m,{"status":"APPROVED","credit":"42.50","address":"new"},"2")
        assert c.statuses()[decision_key("parent")]==Status.VALID
        correction(m,{"status":"REVOKED"},"3")
        assert c.statuses()[decision_key("child")]==Status.INVALID
        assert c.statuses()[decision_key("parent")]==Status.INVALID
        assert m.authorize("parent","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"

def test_baseline_and_handle_scope(tmp_path):
    with RetractClient(tmp_path/"scope.rl") as c:
        m=Middleware(c);old=capture(m,"s","d")
        with pytest.raises(ContractError,match="does not belong"):
            with m.scope("bad") as s:
                s.guard(old,guard("$.status","APPROVED"))
        with pytest.raises(ContractError,match="baseline"):
            with m.scope("invalid") as s:
                obs=s.observe_ref(ReadResult(URI,old.value,"1",capture_content=True))
                s.guard(obs,guard("$.status","REVOKED"))
                s.record("bad",action_intent=INTENT,output=True)
        assert restore(c.history()).scopes["invalid"]["status"]=="aborted"

def test_multiple_guards_are_conjunctive(tmp_path):
    with RetractClient(tmp_path/"and.rl") as c:
        m=Middleware(c)
        with m.scope("s") as s:
            obs=s.observe_ref(ReadResult(URI,{"status":"APPROVED","rate":"1.08"},"1",capture_content=True))
            s.guard(obs,guard("$.status","APPROVED"))
            s.guard(obs,{"guard_version":"1.0","type":"relative_tolerance","path":"$.rate","baseline":"1.08","tolerance":"0.01"})
            s.record("d",action_intent=INTENT,output=True)
        correction(m,{"status":"APPROVED","rate":"1.0908"},"2")
        assert c.statuses()[decision_key("d")]==Status.VALID
        correction(m,{"status":"APPROVED","rate":"1.0908000001"},"3")
        assert c.statuses()[decision_key("d")]==Status.INVALID


def test_pinned_baseline_and_all_guard_diagnostics(tmp_path):
    with RetractClient(tmp_path/"drift.rl") as c:
        m=Middleware(c)
        with m.scope("s") as s:
            obs=s.observe_ref(ReadResult(URI,{"status":"APPROVED","rate":"1.08","credit":"42.50"},"1",capture_content=True))
            s.guard(obs,guard("$.status","APPROVED"))
            s.guard(obs,{"guard_version":"1.0","type":"relative_tolerance","path":"$.rate","baseline":"1.08","tolerance":"0.01"})
            s.guard(obs,guard("$.credit","42.50"))
            s.record("d",action_intent=INTENT,output=True)
        r=correction(m,{"status":"APPROVED","rate":"1.088","credit":"42.50"},"2")
        assert [x["outcome"] for x in r["guard_evaluations"][0]["guard_results"]]==["PASS","PASS","PASS"]
        before=restore(c.history()).decisions["d"]
        r=correction(m,{"status":"REVOKED","rate":"1.096","credit":"42.50"},"3")
        assert [x["outcome"] for x in r["guard_evaluations"][0]["guard_results"]]==["FAIL","FAIL","PASS"]
        after=restore(c.history()).decisions["d"]
        assert after["bindings"]==before["bindings"]
        assert after["dependencies"][0]["guards"][1]["baseline"]=="1.08"
        assert c.statuses()[decision_key("d")]==Status.INVALID
        assert m.authorize("d","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        assert replay(c.history(),tmp_path/"drift-replay.rl")["statuses"]==c.statuses()

def test_legacy_guard_result_replays_without_diagnostics(tmp_path):
    from retract.events import event,hash_json
    with RetractClient(tmp_path/"legacy.rl") as c:
        m=Middleware(c); capture(m,"s","d")
        content={"status":"APPROVED","address":"new"}
        r=c.ingest_event(event("ResourceChanged","legacy-event",resource_uri=URI,previous_fingerprint=m.resource_fingerprint(URI),version_token="2",content_hash=hash_json(content),trust_tier="native",query_signature=None,revalidation=None,content=content),expected_revision=c.revision)
        assert "guard_results" not in r["guard_evaluations"][0]
        assert c.verify_history()["statuses"]==c.statuses()
