from retract.challenge import run
from retract.causal_store import CausalStore
from retract.proof import read_proof,verify_native,verify_proof

def test_export_reopen_and_independent_verify(tmp_path):
    db=tmp_path/"challenge.rl"
    evidence=tmp_path/"proof.json"
    result=run(db,evidence)
    proof=read_proof(evidence)
    assert result["stale_action"]=="BLOCKED"
    assert result["fresh_action"]=="COMMITTED"
    assert result["proof_digest"]==proof["digest"]
    assert verify_proof(proof)
    assert verify_native(db,proof)
    with CausalStore(db) as store:
        assert store.recovery_proof(result["recovery_revision"])==proof
