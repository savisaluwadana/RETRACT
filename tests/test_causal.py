import random
from dataclasses import replace
import pytest
from retract.domain import Status
from retract.causal import Graph, ref, reference_statuses
from retract.recovery import Option, optimize, verify
from retract.certificates import issue, validate

V, I, U = Status.VALID, Status.INVALID, Status.UNKNOWN

def fixture():
    return Graph({"a":V,"b":V,"c":V}, {"first":(("a",),), "down":((ref("first"),),), "redundant":((ref("first"),),("b",)), "other":(("c",),)})

def test_transitive_and_alternative():
    before = fixture()
    after = Graph({**before.facts,"a":I}, before.groups)
    values, affected = after.incremental(before.statuses(),["a"])
    assert values == {"first":I,"down":I,"redundant":V,"other":V}
    assert affected == {"first","down","redundant"}
    assert values == reference_statuses(after)

@pytest.mark.parametrize("seed", range(30))
def test_incremental_against_oracle(seed):
    rng = random.Random(seed)
    facts = {str(i):rng.choice(list(Status)) for i in range(8)}
    groups = {}
    for i in range(40):
        inputs = list(facts) + [ref(k) for k in groups]
        groups[str(i)] = tuple(tuple(rng.sample(inputs, rng.randint(1,3))) for _ in range(rng.randint(1,3)))
    before = Graph(facts, groups)
    changed = Graph({**facts,"0":rng.choice(list(Status))},groups)
    incremental, _ = changed.incremental(before.statuses(),["0"])
    assert incremental == changed.statuses() == reference_statuses(changed)

def test_cycles_and_unknown_dependencies():
    with pytest.raises(ValueError, match="cycle"):
        Graph({},{"a":((ref("b"),),),"b":((ref("a"),),)}).order()
    with pytest.raises(ValueError, match="missing"):
        Graph({},{"a":(("missing",),)}).order()

def recovery_fixture():
    graph = fixture()
    graph = Graph({**graph.facts,"a":I},graph.groups)
    options = [Option("expensive","first",(("c",),),20),Option("cheap","first",(("b",),),5),Option("bad","first",(("a",),),0)]
    return graph, options

def test_exact_and_tampered_repair():
    graph, options = recovery_fixture()
    plan = optimize(graph,["first"],options)
    assert (plan.status,plan.cost,plan.selected) == ("OPTIMAL",5,("cheap",))
    assert verify(graph,plan,options)
    assert not verify(graph,replace(plan,cost=0),options)
    assert not verify(graph,replace(plan,selected=("expensive",),cost=20),options)
    assert not verify(graph,plan,options[:-1])

def test_search_outcomes():
    graph, options = recovery_fixture()
    assert optimize(graph,["first"],options,1).status == "UNKNOWN"
    feasible = optimize(graph,["first"],options,2)
    assert feasible.status == "FEASIBLE" and verify(graph,feasible,options)
    assert optimize(graph,["first"],[options[-1]]).status == "INFEASIBLE"

def test_preserve_valid_decision_and_reject_cycle():
    graph, options = recovery_fixture()
    assert optimize(graph,["first"],[Option("cycle","first",((ref("down"),),),1)]).status == "INFEASIBLE"

def test_stale_and_tampered_certificate():
    graph = fixture()
    cert = issue(graph,1,"action","first",{"amount":100})
    assert validate(graph,1,cert,{"amount":100})
    assert not validate(graph,2,cert,{"amount":100})
    assert not validate(graph,1,cert,{"amount":101})
    assert not validate(graph,1,replace(cert,checksum="bad"),{"amount":100})
