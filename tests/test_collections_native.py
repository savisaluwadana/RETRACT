import pytest

from retract.domain import Status
from retract.events import ContractError,event
from retract.history import replay
from retract.middleware import Middleware,ReadResult
from retract.provenance import decision_key,restore
from retract.sdk import RetractClient

URI="collection://suppliers"
INTENT={"simulated":True,"action":"order"}


def row(price,region="EU",status="APPROVED"):
    return {"region":region,"status":status,"unit_price":price}


def eq(field,value):
    return {"guard_version":"1.0","type":"equals","path":"$."+field,"expected":value}


FILTER=[eq("region","EU"),eq("status","APPROVED")]
MIN={"guard_version":"1.0","type":"query_invariant","aggregate":"min","field":"unit_price",
     "baseline":"42.50","condition":"gte","selected_id":"a"}


def setup(m):
    m.collection_snapshot(URI,sequence=10,members={"a":row("42.50"),"b":row("48.00"),"us":row("1.00","US")})


def capture(m,sid,did,guard=MIN,filters=FILTER,uri=URI):
    with m.scope(sid) as scope:
        q=scope.query_ref(uri,filters=filters)
        if guard is not None: scope.guard(q,guard)
        scope.record(did,action_intent=INTENT,output={"selected":"a"})
    return q


def change(m,seq,member,value):
    return m.collection_changed(URI,sequence=seq,member_id=member,value=value)


@pytest.mark.parametrize("member,value,expected,gate",[
    ("new-us",row("1.00","US"),Status.VALID,"NO_MATCH"),
    ("new-eu",row("60.00"),Status.VALID,"MATCHED"),
    ("new-eu",row("40.00"),Status.INVALID,"MATCHED"),
    ("a",None,Status.INVALID,"MATCHED"),
    ("a",row("50.00"),Status.INVALID,"MATCHED"),
    ("a",row("42.50",status="REVOKED"),Status.INVALID,"MATCHED"),
    ("new-eu",{"region":"EU","status":"APPROVED"},Status.INVALID,"MATCHED"),
    ("unknown",{"region":"EU"},Status.INVALID,"UNAVAILABLE"),
])
def test_collection_scenarios(tmp_path,member,value,expected,gate):
    with RetractClient(tmp_path/"scenario.rl") as c:
        m=Middleware(c);setup(m)
        observed=capture(m,"s","d")
        assert set(observed.value)=={"a","b"}
        old=m.authorize("d","old",INTENT,revision_token=c.revision)
        assert old["outcome"]=="AUTHORIZED"
        r=change(m,11,member,value)
        assert r["query_evaluations"][0]["filter_gate"]==gate
        assert c.statuses()[decision_key("d")]==expected
        assert m.execute(old,INTENT)=="BLOCKED"
        fresh=m.authorize("d","fresh",INTENT,revision_token=c.revision)
        assert fresh["outcome"]==("AUTHORIZED" if expected==Status.VALID else "BLOCKED")
        if gate=="NO_MATCH":
            assert "guard_evaluations" not in r
        else:
            assert r["guard_evaluations"][0]["outcome"]==("PRESERVED" if expected==Status.VALID else "INVALIDATED")
        assert replay(c.history(),tmp_path/"replay.rl")["statuses"]==c.statuses()
        with RetractClient(tmp_path/"replay.rl") as copy:
            assert copy.history()==c.history()


def test_exact_set_and_unguarded_query(tmp_path):
    with RetractClient(tmp_path/"membership.rl") as c:
        m=Middleware(c);setup(m)
        exact={"guard_version":"1.0","type":"query_invariant","aggregate":"exact_set","baseline":["a","b"],"condition":"eq"}
        capture(m,"s1","membership",exact)
        capture(m,"s2","unguarded",None)
        change(m,11,"b",row("49.00"))
        assert c.statuses()=={decision_key("membership"):Status.VALID,decision_key("unguarded"):Status.INVALID}
        change(m,12,"new",row("60.00"))
        assert c.statuses()[decision_key("membership")]==Status.INVALID


def test_multiple_query_bindings_and_subscription_routing(tmp_path):
    with RetractClient(tmp_path/"multi.rl") as c:
        m=Middleware(c);setup(m)
        other="collection://other"
        m.collection_snapshot(other,sequence=1,members={"a":row("42.50")})
        capture(m,"other","other-d",uri=other)
        with m.scope("s") as s:
            one=s.query_ref(URI,filters=FILTER)
            two=s.query_ref(URI,filters=[eq("region","EU")])
            s.guard(one,MIN)
            s.guard(two,MIN)
            s.record("d",action_intent=INTENT,output=True)
        r=change(m,11,"new",row("60.00"))
        assert len(r["query_evaluations"])==2
        assert len(r["guard_evaluations"])==2
        assert c.statuses()[decision_key("d")]==Status.VALID
        assert c.statuses()[decision_key("other-d")]==Status.VALID
        assert m.authorize("d","a",INTENT,revision_token=c.revision)["outcome"]=="AUTHORIZED"
        assert c.verify_history()["statuses"]==c.statuses()


def test_gap_quarantine_and_resync_do_not_resurrect(tmp_path):
    with RetractClient(tmp_path/"gap.rl") as c:
        m=Middleware(c);setup(m);capture(m,"s","d")
        r=change(m,12,"new",row("60.00"))
        assert r["collection"]["outcome"]=="QUARANTINED"
        assert c.statuses()[decision_key("d")]==Status.INVALID
        assert m.authorize("d","a",INTENT,revision_token=c.revision)["outcome"]=="BLOCKED"
        with pytest.raises(ContractError,match="collection unavailable"):
            with m.scope("bad") as s:
                s.query_ref(URI,filters=FILTER)
        with pytest.raises(ContractError,match="stale sequence"):
            change(m,11,"missed",row("30.00"))
        m.collection_snapshot(URI,sequence=12,members={"a":row("42.50"),"b":row("48.00")})
        capture(m,"fresh","fresh-d")
        assert c.statuses()=={decision_key("d"):Status.INVALID,decision_key("fresh-d"):Status.VALID}
        assert c.verify_history()["statuses"]==c.statuses()


def test_query_observation_cannot_be_spoofed_or_changed_as_entity(tmp_path):
    with RetractClient(tmp_path/"spoof.rl") as c:
        m=Middleware(c);setup(m);capture(m,"s","d")
        state=restore(c.history())
        q=next(iter(state.subscriptions[URI].values()))
        ident=state.resources[q["uri"]]["identity"]
        with pytest.raises(ContractError,match="managed query"):
            with m.scope("bad") as s:
                s.observe(ReadResult(q["uri"],q["members"],ident["version_token"],query_signature=q["signature"]))
        with pytest.raises(ContractError,match="managed query"):
            m.correct(ReadResult(q["uri"],{},str(11),query_signature=q["signature"]),previous_fingerprint=m.resource_fingerprint(q["uri"]))


def test_collection_change_during_scope_blocks_stale_close(tmp_path):
    with RetractClient(tmp_path/"stale.rl") as c:
        m=Middleware(c);setup(m)
        with pytest.raises(ContractError,match="stale scoped read"):
            with m.scope("s") as s:
                q=s.query_ref(URI,filters=FILTER)
                s.guard(q,MIN)
                s.record("d",action_intent=INTENT,output=True)
                change(m,11,"new",row("40.00"))
        assert decision_key("d") not in c.statuses()
        assert restore(c.history()).scopes["s"]["status"]=="aborted"
