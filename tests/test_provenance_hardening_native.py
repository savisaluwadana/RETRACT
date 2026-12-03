import copy
import json
import pytest
from retract.domain import Status,digest
from retract.events import ContractError,hash_json
from retract.middleware import Middleware,ReadResult
from retract.provenance import restore,decision_key
from retract.provenance_proof import verify,read
from retract.sdk import RetractClient

INTENT={"simulated":True,"action":"order"}
def eq(path,value):
    return {"guard_version":"1.0","type":"equals","path":path,"expected":value}

def capture(m,sid,did,uri,output):
    with m.scope(sid) as s:
        s.observe(ReadResult(uri,True,"v1"))
        s.record(did,action_intent=INTENT,output=output)
    return output

@pytest.mark.parametrize("new_output,guarded,expected",[
    ({"supplier":"a","note":"old"},False,Status.VALID),
    ({"supplier":"b","note":"new"},False,Status.INVALID),
    ({"supplier":"a","note":"new"},True,Status.VALID),
    ({"supplier":"b","note":"new"},True,Status.INVALID),
])
def test_nested_replacement_two_gate_and_transitive(tmp_path,new_output,guarded,expected):
    with RetractClient(tmp_path/"nested.rl") as c:
        m=Middleware(c)
        original={"supplier":"a","note":"old"}
        capture(m,"child-s","child","tool://primary",original)
        with m.scope("parent-s") as s:
            h=s.consume_ref("child",original,capture_content=guarded)
            if guarded: s.guard(h,eq("$.supplier","a"))
            s.record("parent",action_intent=INTENT,output=True)
        with m.scope("grand-s") as s:
            s.consume("parent",True)
            s.record("grand",action_intent=INTENT,output=True)
        m.correct(ReadResult("tool://primary",False,"v2"),previous_fingerprint=m.resource_fingerprint("tool://primary"))
        assert c.statuses()[decision_key("grand")]==Status.INVALID
        capture(m,"fresh-s","fresh","tool://backup",new_output)
        old=restore(c.history()).decisions["child"]["revision"]
        result=m.replace_output("child","fresh",new_output,previous_output_revision=old,capture_content=guarded)
        assert result["output_evaluations"][0]["child_valid"] is True
        assert c.statuses()[decision_key("child")]==Status.VALID
        assert c.statuses()[decision_key("parent")]==expected
        assert c.statuses()[decision_key("grand")]==expected
        a=m.authorize("grand","a",INTENT,revision_token=c.revision)
        assert a["outcome"]==("AUTHORIZED" if expected==Status.VALID else "BLOCKED")
        if expected==Status.VALID: assert m.execute(a,INTENT)=="COMMITTED"
        proof=c.export_provenance_proof(tmp_path/"proof.json")
        assert verify(proof)
        assert verify(read(tmp_path/"proof.json"),expected_digest=proof["digest"])
        assert c.verify_history()["statuses"]==c.statuses()

def test_replacement_cycle_and_invalid_replacement(tmp_path):
    with RetractClient(tmp_path/"cycle.rl") as c:
        m=Middleware(c);capture(m,"s","child","tool://primary",True)
        with m.scope("candidate") as s:
            s.consume("child",True)
            s.record("candidate",action_intent=INTENT,output=True)
        old=restore(c.history()).decisions["child"]["revision"]
        before=c.history()
        with pytest.raises(ValueError,match="cycle"):
            m.replace_output("child","candidate",True,previous_output_revision=old)
        assert c.history()==before
        m.correct(ReadResult("tool://primary",False,"v2"),previous_fingerprint=m.resource_fingerprint("tool://primary"))
        with pytest.raises(ContractError,match="not valid"):
            m.replace_output("child","candidate",True,previous_output_revision=old)

def rehash(proof):
    previous="0"*64
    for e in proof["body"]["witness"]:
        e["body"]["previous"]=previous
        e["hash"]=digest(e["body"])
        previous=e["hash"]
    proof["body"]["verdict"]["journal_head"]=previous
    proof["digest"]=hash_json(proof["body"])

def test_projected_capture_and_tamper_witness(tmp_path):
    with RetractClient(tmp_path/"projected.rl") as c:
        m=Middleware(c); uri="tool://supplier"
        paths=("$.status","$.rate")
        raw={"status":"APPROVED","rate":"1.08","secret":"NEVER_STORE_ME"}
        with m.scope("s") as s:
            h=s.observe_ref(ReadResult(uri,raw,"v1",projection_paths=paths))
            assert h.value=={"status":"APPROVED","rate":"1.08"}
            s.guard(h,eq("$.status","APPROVED"))
            s.guard(h,{"guard_version":"1.0","type":"relative_tolerance","path":"$.rate","baseline":"1.08","tolerance":"0.01"})
            s.record("d",action_intent=INTENT,output=True)
        with pytest.raises(ContractError,match="not covered"):
            with m.scope("bad") as s:
                h=s.observe_ref(ReadResult(uri,raw,"v1",projection_paths=paths))
                s.guard(h,eq("$.secret","NEVER_STORE_ME"))
                s.record("bad",action_intent=INTENT,output=True)
        # The rejected guard itself was never committed.
        assert "NEVER_STORE_ME" not in json.dumps(c.history())
        m.correct(ReadResult(uri,{"status":"APPROVED","rate":"1.088","secret":"NEW_SECRET"},"v2",projection_paths=paths),previous_fingerprint=m.resource_fingerprint(uri))
        assert c.statuses()[decision_key("d")]==Status.VALID
        m.correct(ReadResult(uri,{"status":"APPROVED","rate":"1.096"},"v3",projection_paths=paths),previous_fingerprint=m.resource_fingerprint(uri))
        assert c.statuses()[decision_key("d")]==Status.INVALID
        proof=c.export_provenance_proof(tmp_path/"proof.json")
        assert verify(proof)
        assert "NEW_SECRET" not in json.dumps(proof)
        for mutation in ("baseline","projection","outcome"):
            bad=copy.deepcopy(proof)
            for e in bad["body"]["witness"]:
                p=e["body"]["payload"]; ev=p.get("event",{})
                if mutation=="baseline" and ev.get("kind")=="DecisionRecorded":
                    ev["payload"]["dependencies"][0]["guards"][1]["baseline"]="1.09"
                    break
                if mutation=="projection" and ev.get("kind")=="ResourceObserved":
                    ev["payload"]["projection_paths"]=["$.rate","$.status2"]
                    break
                if mutation=="outcome" and p.get("result",{}).get("guard_evaluations"):
                    p["result"]["guard_evaluations"][0]["outcome"]="INVALIDATED"
                    break
            rehash(bad)
            assert not verify(bad)

def test_query_witness_gap_tamper_and_quarantine(tmp_path):
    with RetractClient(tmp_path/"query.rl") as c:
        m=Middleware(c); uri="collection://suppliers"
        m.collection_snapshot(uri,sequence=1,members={"a":{"price":"42.50"}})
        with m.scope("s") as s:
            h=s.query_ref(uri,filters=[])
            s.guard(h,{"guard_version":"1.0","type":"query_invariant","aggregate":"min","field":"price","baseline":"42.50","condition":"gte","selected_id":"a"})
            s.record("d",action_intent=INTENT,output=True)
        m.collection_changed(uri,sequence=2,member_id="b",value={"price":"50.00"})
        m.collection_changed(uri,sequence=3,member_id="c",value={"price":"40.00"})
        proof=c.export_provenance_proof(tmp_path/"proof.json")
        assert verify(proof)
        bad=copy.deepcopy(proof)
        events=bad["body"]["witness"]
        events[:]=[e for e in events if not (e["body"]["payload"]["event"]["kind"]=="CollectionChanged" and e["body"]["payload"]["event"]["payload"]["sequence"]==2)]
        for i,e in enumerate(events,1):
            e["body"]["revision"]=i
            e["body"]["payload"]["result"]["revision"]=i
        bad["body"]["verdict"]["revision"]=len(events)
        rehash(bad)
        assert not verify(bad)
        m.collection_changed(uri,sequence=5,member_id="d",value={"price":"60.00"})
        quarantined=c.export_provenance_proof(tmp_path/"quarantine.json")
        assert verify(quarantined)
        assert quarantined["body"]["verdict"]["collections"][uri]["status"]=="QUARANTINED"
