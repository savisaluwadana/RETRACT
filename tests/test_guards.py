import json
from pathlib import Path
import pytest
from retract.events import canonical_bytes,hash_json,ContractError,event
from retract.guards import evaluate_guard,validate_guard

def test_golden_vectors():
    vectors=json.loads((Path(__file__).parent/"fixtures"/"canonical-v1.json").read_text())
    assert len(vectors)==18
    for v in vectors:
        assert canonical_bytes(v["value"]).decode()==v["canonical"]
        assert hash_json(v["value"])==v["sha256"]

def eq(expected="APPROVED"):
    return {"guard_version":"1.0","type":"equals","path":"$.status","expected":expected}

@pytest.mark.parametrize("value",[{},{"status":None},{"status":False},{"status":1},{"status":"REVOKED"},[],None])
def test_fail_closed(value):
    assert not evaluate_guard(eq(),value)

def test_typed_equality():
    assert evaluate_guard(eq(),{"status":"APPROVED"})
    assert not evaluate_guard(eq(True),{"status":1})
    assert not evaluate_guard(eq(1),{"status":True})

def test_exact_tolerance():
    g={"guard_version":"1.0","type":"relative_tolerance","path":"$.rate","baseline":"1.08","tolerance":"0.01"}
    assert evaluate_guard(g,{"rate":"1.0908"})
    assert evaluate_guard(g,{"rate":"1.0692"})
    assert not evaluate_guard(g,{"rate":"1.090800000000000000000000000000001"})
    assert not evaluate_guard(g,{"rate":1.08})
    assert not evaluate_guard(g,{"rate":"NaN"})
    assert not evaluate_guard(g,{"rate":"1e0"})
    g["baseline"]="0.00"
    assert not evaluate_guard(g,{"rate":"0"})
    with pytest.raises(ValueError): validate_guard(g)

def test_membership():
    g={"guard_version":"1.0","type":"one_of","path":"$.status","expected":["APPROVED","REVIEWED"]}
    assert evaluate_guard(g,{"status":"REVIEWED"})
    assert not evaluate_guard(g,{"status":"REVOKED"})

def test_content_hash_binding():
    p=dict(observation_id="o",scope_id="s",resource_uri="tool://x",version_token="1",content_hash=hash_json({"status":"APPROVED"}),trust_tier="native",query_signature=None,revalidation=None,content={"status":"REVOKED"})
    with pytest.raises(ContractError,match="content hash mismatch"):
        event("ResourceObserved","e",**p)
