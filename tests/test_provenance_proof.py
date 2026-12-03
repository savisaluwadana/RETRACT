import copy
import subprocess
import sys
import pytest
from retract.events import event,hash_json
from retract.domain import digest
from retract.projections import project,projected_hash
from retract.provenance_proof import build,verify
from retract.provenance_state import State,decision_key

def test_projection_paths_are_part_of_hash():
    raw={"status":"APPROVED","bank":"SECRET","details":{"region":"EU","tax":"SECRET"}}
    paths=["$.status","$.details.region"]
    value=project(raw,paths)
    assert value=={"status":"APPROVED","details":{"region":"EU"}}
    assert projected_hash(value,paths)==projected_hash(value,list(reversed(paths)))
    assert projected_hash(value,paths)!=projected_hash(value,paths+["$.unused"])

def test_storage_free_import():
    code="import sys; import retract.provenance_proof; assert not any(n in sys.modules for n in ('relate','retract.storage','retract.causal_store','retract.provenance','retract.sdk'))"
    subprocess.run([sys.executable,"-c",code],check=True)

def test_genesis_and_bad_envelope():
    proof=build([])
    assert verify(proof,expected_head="0"*64)
    assert not verify(proof,expected_digest="1"*64)
    proof["body"]["verdict"]["revision"]=1
    proof["digest"]=hash_json(proof["body"])
    assert not verify(proof)
