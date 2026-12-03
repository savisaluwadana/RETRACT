import pytest
from retract.events import canonical_bytes,hash_json,event,parse_event,ContractError

def test_canonical_golden_vector():
    value={"z":"😀","é":"é","a":[True,None,-4,"\\n"]}
    assert canonical_bytes(value)==b'{"a":[true,null,-4,"\\\\n"],"z":"\\ud83d\\ude00","\\u00e9":"\\u00e9"}'
    assert hash_json(value)==hash_json(dict(reversed(list(value.items()))))

@pytest.mark.parametrize("bad",[1.1,float("nan"),2**53,{1:"key"},"\ud800"])
def test_restricted_json(bad):
    with pytest.raises(ContractError): canonical_bytes(bad)

def test_duplicate_json_and_unknown_field():
    with pytest.raises(ContractError): parse_event('{"event_id":"a","event_id":"b"}')
    with pytest.raises(ContractError): event("ScopeOpened","e1",scope_id="s",parent_scope_id=None,unexpected=True)

def test_snapshot_requires_safe_recipe():
    p=dict(scope_id="s",observation_id="o",resource_uri="tool://supplier",version_token="a"*64,content_hash="a"*64,trust_tier="snapshot",query_signature=None,revalidation=None)
    with pytest.raises(ContractError): event("ResourceObserved","e1",**p)
    p["revalidation"]={"tool_name":"supplier","canonical_args":{"id":1},"idempotent_read_only":False}
    with pytest.raises(ContractError): event("ResourceObserved","e1",**p)
    p["revalidation"]["idempotent_read_only"]=True
    assert event("ResourceObserved","e1",**p)["payload"]==p

def test_guards_reserved_on_edges():
    with pytest.raises(ContractError):
        event("DecisionRecorded","e",scope_id="s",decision_id="d",action_intent={},output_hash="a"*64,dependencies=[{"observation_id":"o","guards":[{"type":"equals"}]}])
