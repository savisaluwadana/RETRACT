import pytest

from retract.collections import matches, normalized_filter, select_members, evaluate_query_guard
from retract.events import ContractError, event, hash_json


def eq(field, value):
    return {"guard_version":"1.0","type":"equals","path":"$."+field,"expected":value}


def minimum(selected="a"):
    return {"guard_version":"1.0","type":"query_invariant","aggregate":"min","field":"unit_price",
            "baseline":"42.50","condition":"gte","selected_id":selected}


def exact(*ids):
    return {"guard_version":"1.0","type":"query_invariant","aggregate":"exact_set",
            "baseline":sorted(ids),"condition":"eq"}


def test_filters_are_canonical_and_three_valued():
    filters=[eq("region","EU"),eq("status","APPROVED")]
    assert normalized_filter(filters)==normalized_filter(list(reversed(filters)))
    assert matches({"region":"EU","status":"APPROVED"},filters) is True
    assert matches({"region":"US"},filters) is False
    assert matches({"region":"EU"},filters) is None
    assert matches({"region":"EU","status":None},filters) is None
    assert matches({"region":"EU","status":1},filters) is None
    assert select_members({"a":{"region":"EU"}},filters) is None
    assert select_members({"a":{"region":"US"}},filters)=={}


@pytest.mark.parametrize("members,expected",[
    ({"a":{"unit_price":"42.50"}},True),
    ({"a":{"unit_price":"42.500"},"b":{"unit_price":"43.00"}},True),
    ({"a":{"unit_price":"42.50"},"b":{"unit_price":"42.49"}},False),
    ({"b":{"unit_price":"43.00"}},False),
    ({"a":{"unit_price":"43.00"}},False),
    ({"a":{"unit_price":"42.50"},"b":{}},False),
    ({"a":{"unit_price":"42.50"},"b":{"unit_price":"not-a-number"}},False),
    ({"a":{"unit_price":"42.50"},"b":{"unit_price":43}},False),
    ({},False),
])
def test_minimum_bound_requires_original_winner(members,expected):
    assert evaluate_query_guard(minimum(),members) is expected


def test_exact_set_observes_membership_not_payload():
    assert evaluate_query_guard(exact("a","b"),{"a":{},"b":{"x":1}})
    assert not evaluate_query_guard(exact("a","b"),{"a":{}})
    assert not evaluate_query_guard(exact("a","b"),{"a":{},"b":{},"c":{}})


def test_collection_event_validation():
    with pytest.raises(ContractError):
        event("CollectionChanged","e",collection_uri="tool://suppliers",sequence=1,member_id="a",value={})
    with pytest.raises(ContractError):
        event("CollectionChanged","e",collection_uri="collection://suppliers",sequence=True,member_id="a",value={})
    with pytest.raises(ContractError):
        event("CollectionChanged","e",collection_uri="collection://suppliers",sequence=1,member_id="a",value=[])
    with pytest.raises(ContractError):
        event("QueryObserved","e",collection_uri="collection://suppliers",scope_id="s",observation_id="o",
              filter=[minimum()])
    with pytest.raises(ContractError):
        event("DecisionRecorded","e",scope_id="s",decision_id="d",action_intent={},
              dependencies=[{"observation_id":"o","guards":[{"guard_version":"1.0","type":"query_invariant",
                 "aggregate":"exact_set","baseline":["a","a"],"condition":"eq"}]}],output_hash=hash_json(True))
