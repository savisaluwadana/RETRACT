from copy import deepcopy
import pytest
from retract.causal import Graph,ref
from retract.domain import Status,digest,canonical
from retract.recovery import Option,optimize,apply_options
from retract.proof import create_proof,verify_proof,write_proof,read_proof,parse_proof

def sample():
    graph=Graph({"old":Status.INVALID,"good":Status.VALID},{"a":(("old",),),"down":((ref("a"),),),"other":(("good",),)})
    options=[Option("repair","a",(("good",),),3),Option("fail","a",(("old",),),0)]
    plan=optimize(graph,["a"],options)
    after=apply_options(graph,[options[0]])
    return create_proof(graph,after,plan,options,8)

def test_round_trip(tmp_path):
    proof=sample()
    path=tmp_path/"proof.json"
    write_proof(path,proof)
    assert read_proof(path)==proof
    assert verify_proof(read_proof(path),proof["digest"])
    assert not verify_proof(proof,"0"*64)
    with pytest.raises(FileExistsError):
        write_proof(path,proof)

@pytest.mark.parametrize("field,value", [("cost",0),("selected",["fail"]),("status","UNKNOWN"),("targets",["missing"])])
def test_plan_tampering_even_with_rehashed_envelope(field,value):
    proof=sample()
    proof["body"]["plan"][field]=value
    proof["digest"]=digest(proof["body"])
    assert not verify_proof(proof)

def test_forged_post_state_and_status():
    proof=sample()
    proof["body"]["after"]["groups"]["other"]=[["old"]]
    proof["body"]["after_status"]["other"]="INVALID"
    proof["digest"]=digest(proof["body"])
    assert not verify_proof(proof)

def test_bad_revision_and_checksum():
    proof=sample()
    bad=deepcopy(proof)
    bad["body"]["base_revision"]=0
    assert not verify_proof(bad)
    bad["digest"]=digest(bad["body"])
    assert not verify_proof(bad)

def test_duplicate_keys_and_nonfinite():
    with pytest.raises(ValueError):
        parse_proof('{"body":1,"body":2}')
    with pytest.raises(ValueError):
        parse_proof('{"body":NaN}')

def test_altered_catalog():
    proof=sample()
    proof["body"]["catalog"][0]["cost"]=2
    proof["digest"]=digest(proof["body"])
    assert not verify_proof(proof)
