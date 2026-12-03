import pytest
from retract import RetractClient,Status,RevisionConflict
from retract.agent import AgentGateway,ActionSpec
from retract.llm import ModelAgent,ProposalError
from retract.llm_demo import run
from retract.proof import read_proof,verify_proof

def local(action):
    return {"done":True,"done_reason":"stop","message":{"content":'{"action_id":"'+action+'"}'}}

def test_model_adapter_native_lifecycle(tmp_path):
    choices=iter(["standard","expedited"])
    agent=ModelAgent("ollama","fixture",transport=lambda *a:local(next(choices)))
    proof=tmp_path/"proof.json"
    result=run(tmp_path/"llm.rl",agent,proof_path=proof)
    assert result["original_selection"]=="standard"
    assert result["stale_action"]=="BLOCKED"
    assert result["fresh_selection"]=="expedited"
    assert result["fresh_action"]=="COMMITTED"
    assert result["after"]["balances"]=={"treasury":80000,"vendor":20000}
    assert len(result["after"]["postings"])==2
    assert result["activity"][0]["observed_revision"]==result["original_revision"]
    assert result["activity"][1]["observed_revision"]==result["fresh_revision"]
    assert verify_proof(read_proof(proof))

def test_model_cannot_authorize_unknown_action(tmp_path):
    path=tmp_path/"invalid.rl"
    agent=ModelAgent("ollama","fixture",transport=lambda *a:local("unsupported"))
    with pytest.raises(ProposalError):
        run(path,agent)
    with RetractClient(path) as client:
        assert client.payment_report()["postings"]==[]
        assert all(e["body"]["kind"]!="execute" for e in client.history())

def test_live_adapter_revision_race(tmp_path):
    with RetractClient(tmp_path/"race.rl") as c:
        e=c.observe("e",True)
        c.decide("d",[[e]])
        gate=AgentGateway(c,[ActionSpec.simulated("a","d",{"simulated":True})])
        def transport(*_):
            c.observe("correction",True)
            return local("a")
        agent=ModelAgent("ollama","fixture",transport=transport)
        with pytest.raises(RevisionConflict):
            gate.propose(agent)
        assert all(event["body"]["kind"]!="execute" for event in c.history())
