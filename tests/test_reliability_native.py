from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from retract import RetractClient,Status,Option,RevisionConflict
from retract.native_bench import measure
from retract.causal_store import CausalStore
from retract.storage import write

def test_native_benchmark_smoke():
    for dense in (False,True):
        sample=measure(20,42,dense,replay=True)
        assert sample["correct"] and sample["reopened"]
        assert sample["affected"]==(20 if dense else 2)
        assert sample["registration_ns"]["count"]==20
        assert sample["replay_ns"]>0

@pytest.mark.parametrize("seed",range(8))
def test_correction_execution_linearization(tmp_path,seed):
    path=tmp_path/f"race-{seed}.rl"
    with RetractClient(path) as c:
        e=c.observe("approval",True)
        c.decide("pay",[[e]])
        payload={"simulated":True,"amount":100}
        cert=c.authorize("a","pay",payload)
        barrier=Barrier(2)
        def correct():
            barrier.wait(timeout=5)
            while True:
                try:
                    c.observe("approval",False,status=Status.INVALID)
                    return
                except RevisionConflict:
                    pass
        def execute():
            barrier.wait(timeout=5)
            return c.execute(cert,payload)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(correct)
            second=pool.submit(execute)
            first.result(timeout=15)
            result=second.result(timeout=15)
        history=c.history()
        kinds=[e["body"]["kind"] for e in history]
        if result=="COMMITTED":
            assert kinds==["observe","register","execute","observe"]
        else:
            assert result=="BLOCKED"
            assert kinds==["observe","register","observe"]
        assert c.statuses()["pay"]==Status.INVALID
        assert c.verify_history()["revision"]==len(history)

def test_recovery_rollback_after_event_append(tmp_path,monkeypatch):
    import retract.causal_store as module
    path=tmp_path/"rollback.rl"
    with RetractClient(path) as c:
        bad=c.observe("bad",False,status=Status.INVALID)
        good=c.observe("good",True)
        c.decide("pay",[[bad]])
        plan=c.plan(["pay"],[Option("fix","pay",((good.id,),),1)])
        history=c.history()
        original=module.append
        def fail(conn,revision,kind,payload):
            original(conn,revision,kind,payload)
            if kind=="recover":
                raise RuntimeError("injected after journal append")
        with monkeypatch.context() as patch:
            patch.setattr(module,"append",fail)
            with pytest.raises(RuntimeError,match="injected"):
                c.apply(plan)
        assert c.history()==history
        assert c.statuses()["pay"]==Status.INVALID
        with pytest.raises(KeyError):
            c.proof(c.revision+1)
        assert c.apply(plan)==len(history)+1
        assert c.verify_history()["revision"]==len(history)+1

def test_policy_ledger_rollback_after_event_append(tmp_path,monkeypatch):
    import retract.causal_store as module
    from retract.policy import PaymentPolicy
    with RetractClient(tmp_path/"ledger.rl") as c:
        c.configure_payments(PaymentPolicy("USD",{"a":100,"b":0},100,("b",)))
        evidence=c.observe("approval:b",True)
        c.decide("pay",[[evidence]])
        payload={"simulated":True,"currency":"USD","source":"a","destination":"b","amount_minor":40}
        cert=c.authorize("transfer","pay",payload)
        original=module.append
        before=c.history()
        def fail(conn,revision,kind,payload):
            original(conn,revision,kind,payload)
            if kind=="execute":
                raise RuntimeError("injected")
        with monkeypatch.context() as patch:
            patch.setattr(module,"append",fail)
            with pytest.raises(RuntimeError,match="injected"):
                c.execute(cert,payload)
        assert c.history()==before
        assert c.payment_report()["balances"]=={"a":100,"b":0}
        assert not c.payment_report()["postings"]
        assert c.execute(cert,payload)=="COMMITTED"
        assert c.payment_report()["balances"]=={"a":60,"b":40}
