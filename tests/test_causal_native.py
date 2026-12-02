from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import pytest
from retract.causal_store import CausalStore
from retract.causal import ref
from retract.domain import Decision, Status
from retract.recovery import Option
from retract.store import RevisionConflict

def test_native_recovery_lifecycle(tmp_path):
    path = tmp_path / "causal.rl"
    with CausalStore(path) as store:
        primary = store.observe("primary",True,expected_revision=0)
        backup = store.observe("backup",True,expected_revision=1)
        store.register(Decision("risk",((primary.id,),)),expected_revision=2)
        store.register(Decision("payment",((ref("risk"),),)),expected_revision=3)
        store.register(Decision("alternative",((primary.id,),(backup.id,))),expected_revision=4)
        stale = store.certificate("payment-1","payment",{"amount":100})
        store.observe("primary",False,Status.INVALID,expected_revision=5)
        assert store.impacted(primary.id) == ["alternative","payment","risk"]
        assert store.decision_status("alternative") == Status.VALID
        assert store.decision_status("payment") == Status.INVALID
        assert store.execute(stale,{"amount":100}) == "BLOCKED"
        options = [Option("repair-risk","risk",((backup.id,),),5)]
        revision, plan = store.plan(["risk"],options)
        assert plan.status == "OPTIMAL"
        with pytest.raises(ValueError):
            store.apply(replace(plan,cost=1),options,expected_revision=revision)
        assert store.revision() == revision
        store.apply(plan,options,expected_revision=revision)
        with pytest.raises(RevisionConflict):
            store.apply(plan,options,expected_revision=revision)
        assert store.decision_status("payment") == Status.VALID
        fresh = store.certificate("payment-1","payment",{"amount":100})
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _:store.execute(fresh,{"amount":100}),range(4)))
        assert outcomes.count("COMMITTED") == 1
        assert outcomes.count("ALREADY_COMMITTED") == 3
        with pytest.raises(ValueError):
            store.execute(fresh,{"amount":101})
    with CausalStore(path) as store:
        assert store.decision_status("payment") == Status.VALID
        assert store.execute(fresh,{"amount":100}) == "ALREADY_COMMITTED"
