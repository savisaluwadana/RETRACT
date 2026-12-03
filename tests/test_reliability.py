"""Adversarial storage-independent tests and an independent enumeration oracle."""
from dataclasses import replace
from itertools import product
import random
import pytest
from retract.causal import Graph,ref,reference_statuses
from retract.domain import Status
from retract.recovery import Option,optimize,verify

@pytest.mark.parametrize("seed",range(25))
def test_randomized_multitarget_optimum(seed):
    rng=random.Random(seed)
    facts={"good":Status.VALID,"bad":Status.INVALID,"unknown":Status.UNKNOWN}
    graph=Graph(facts,{"a":(("bad",),),"b":((ref("a"),),),"preserved":(("good",),(ref("b"),))})
    options=[]
    for target in ("a","b"):
        for index in range(4):
            dependency=rng.choice(["good","bad","unknown",ref("b" if target=="a" else "a")])
            options.append(Option(f"{target}-{index}",target,((dependency,),),rng.randrange(12)))
    candidates=[]
    for a,b in product(options[:4],options[4:]):
        candidate=Graph(facts,{**graph.groups,"a":a.groups,"b":b.groups})
        try:
            actual=reference_statuses(candidate)
        except ValueError:
            continue
        if all(v==Status.VALID for v in actual.values()):
            candidates.append((a.cost+b.cost,(a.id,b.id)))
    plan=optimize(graph,["b","a"],options)
    if candidates:
        assert plan.status=="OPTIMAL"
        assert (plan.cost,plan.selected)==min(candidates)
        assert verify(graph,plan,options)
        assert not verify(graph,replace(plan,explored=1),options)
        assert not verify(graph,replace(plan,cost=True),options)
    else:
        assert plan.status=="INFEASIBLE"
        assert not verify(graph,plan,options)

def test_deep_chain_oracle_and_cycle():
    groups={"d0":(("good",),)}
    for i in range(1,2500):
        groups[f"d{i}"]=((ref(f"d{i-1}"),),)
    graph=Graph({"good":Status.VALID},groups)
    assert reference_statuses(graph)==graph.statuses()
    groups["d0"]=((ref("d2499"),),)
    with pytest.raises(ValueError,match="cycle"):
        reference_statuses(graph)

def test_duplicate_and_malformed_options():
    graph=Graph({"good":Status.VALID},{"a":(("good",),)})
    for groups in ((("good","good"),),((False,),),(("",),)):
        with pytest.raises(ValueError):
            optimize(graph,["a"],[Option("bad","a",groups,0)])

def test_one_shot_catalog_iterable():
    graph=Graph({"good":Status.VALID},{"a":(("good",),)})
    options=[Option("repair","a",(("good",),),0)]
    assert verify(graph,optimize(graph,["a"],iter(options)),iter(options))
