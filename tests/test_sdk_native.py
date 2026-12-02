from dataclasses import replace
import pytest
from retract import RetractClient,decision_ref
from retract.domain import Status
from retract.recovery import Option
from retract.store import RevisionConflict
from retract.agent import ActionSpec,AgentGateway,deterministic_agent
from retract.agent_demo import run
from retract.proof import read_proof,verify_proof

def test_sdk_pinned_evidence_and_reopen(tmp_path):
    path=tmp_path/"sdk.rl"
    with RetractClient(path) as c:
        primary=c.observe("primary",True)
        assert c.current("primary")==primary
        c.decide("risk",[[primary]])
        c.decide("settlement",[[decision_ref("risk")]])
        stale=c.authorize("a","settlement",{"simulated":True})
        c.observe("primary",False,status=Status.INVALID)
        assert c.current("primary").version==2
        assert c.impacted(primary)==("risk","settlement")
        assert c.execute(stale,{"simulated":True})=="BLOCKED"
        with pytest.raises(RevisionConflict):
            c.observe("x",True,expected_revision=0)
        with pytest.raises(KeyError):
            c.current("missing")
    with RetractClient(path) as c:
        assert c.statuses()["settlement"]==Status.INVALID

def test_preview_isolation_and_stale_plan(tmp_path):
    with RetractClient(tmp_path/"preview.rl") as c:
        bad=c.observe("revoked",False,status=Status.INVALID)
        good=c.observe("good",True)
        c.decide("target",[[bad]])
        c.decide("downstream",[[decision_ref("target")]])
        opts=[Option("bad","target",((bad.id,),),0),Option("good","target",((good.id,),),5)]
        before=c.statuses()
        rev=c.revision
        branches=dict(c.previews(["target"],opts))
        assert not branches["bad"].valid
        assert branches["good"].valid
        assert branches["good"].restored==("downstream","target")
        assert c.statuses()==before and c.revision==rev
        plan=c.plan(["target"],opts)
        c.observe("other",True)
        with pytest.raises(RevisionConflict):
            c.apply(plan)

def test_agent_catalog_guard(tmp_path):
    with RetractClient(tmp_path/"agent.rl") as c:
        fact=c.observe("approved",True)
        c.decide("pay",[[fact]])
        gateway=AgentGateway(c,[ActionSpec.simulated("a","pay",{"simulated":True,"amount":100})])
        with pytest.raises(ValueError):
            gateway.propose(lambda ctx:"invented-tool")
        with pytest.raises(ValueError):
            gateway.propose(lambda ctx:{"id":"a"})
        proposal=gateway.propose(deterministic_agent)
        with pytest.raises(ValueError):
            gateway.commit(replace(proposal,payload_json='{"simulated":true,"amount":1000000}'))
        assert gateway.commit(proposal)=="COMMITTED"
        assert gateway.commit(proposal)=="ALREADY_COMMITTED"

def test_external_agent_demo(tmp_path):
    path=tmp_path/"demo.rl"
    evidence=tmp_path/"proof.json"
    calls=[]
    def choose(context):
        calls.append(context)
        return "payment-1"
    result=run(path,evidence,choose)
    assert len(calls)==2
    assert result["stale_action"]=="BLOCKED"
    assert result["fresh_action"]=="COMMITTED"
    assert result["plan"]["cost"]==5
    assert result["alternatives"]["backup"]["valid"]
    assert not result["alternatives"]["revoked"]["valid"]
    assert verify_proof(read_proof(evidence))

def test_agent_context_revision_race(tmp_path):
    with RetractClient(tmp_path/"race.rl") as c:
        evidence=c.observe("approved",True)
        c.decide("pay",[[evidence]])
        gateway=AgentGateway(c,[ActionSpec.simulated("a","pay",{"simulated":True})])
        def racing_agent(ctx):
            assert ctx["revision"]==c.revision
            # Even an unrelated update conservatively invalidates old context.
            c.observe("unrelated",True)
            return "a"
        with pytest.raises(RevisionConflict):
            gateway.propose(racing_agent)
        proposal=gateway.propose(deterministic_agent)
        assert gateway.commit(proposal)=="COMMITTED"
