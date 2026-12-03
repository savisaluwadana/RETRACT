import pytest
from concurrent.futures import ThreadPoolExecutor
from retract import RetractClient,Status,Option,RevisionConflict
from retract.policy import PaymentPolicy,PolicyViolation
from retract.payment_demo import run

def seed(c,reversible=("vendor",)):
    c.configure_payments(PaymentPolicy("USD",{"treasury":100,"vendor":0},70,reversible))
    approval=c.observe("approval:vendor",True)
    backup=c.observe("backup",True)
    c.decide("pay",[[approval]])
    return approval,backup

def payload(amount=60,source="treasury",dest="vendor"):
    return {"simulated":True,"currency":"USD","source":source,"destination":dest,"amount_minor":amount}

def execute(c,id,amount=60):
    p=payload(amount)
    return c.execute(c.authorize(id,"pay",p),p)

def test_liquidity_limit_and_exactly_once(tmp_path):
    with RetractClient(tmp_path/"policy.rl") as c:
        seed(c)
        p=payload()
        cert=c.authorize("a","pay",p)
        assert c.execute(cert,p)=="COMMITTED"
        assert c.execute(cert,p)=="ALREADY_COMMITTED"
        revision=c.revision
        for amount in (0,71,41,True):
            with pytest.raises(PolicyViolation):
                execute(c,"b",amount)
        assert c.revision==revision
        assert c.payment_report()["balances"]=={"treasury":40,"vendor":60}
        assert len(c.payment_report()["postings"])==2
        assert c.verify_history()["revision"]==revision

def test_latched_obligation_and_compensation(tmp_path):
    path=tmp_path/"policy.rl"
    with RetractClient(path) as c:
        approval,backup=seed(c)
        assert execute(c,"a")=="COMMITTED"
        c.observe("approval:vendor",False,status=Status.INVALID)
        assert c.payment_report()["obligations"][0]["status"]=="OPEN"
        options=[Option("backup","pay",((backup.id,),),5)]
        revision=c.revision
        with pytest.raises(PolicyViolation,match="open remediation"):
            c.apply(c.plan(["pay"],options))
        assert c.revision==revision
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes=list(pool.map(lambda _:c.remediate("a","COMPENSATE",expected_revision=revision),range(4)))
        assert outcomes.count("COMPENSATED")==1
        assert outcomes.count("ALREADY_COMPENSATED")==3
        assert c.payment_report()["balances"]=={"treasury":100,"vendor":0}
        assert len(c.payment_report()["postings"])==4
        c.apply(c.plan(["pay"],options))
        # A valid graph is not a substitute for direct payment authorization.
        with pytest.raises(PolicyViolation,match="counterparty"):
            execute(c,"b")
        assert c.verify_history()["revision"]==c.revision
    with RetractClient(path) as c:
        assert c.payment_report()["obligations"][0]["status"]=="COMPENSATED"
        assert c.payment_report()["balances"]=={"treasury":100,"vendor":0}

def test_irreversible_escalation_freezes_new_transfers(tmp_path):
    with RetractClient(tmp_path/"final.rl") as c:
        _,backup=seed(c,())
        execute(c,"a")
        c.observe("approval:vendor",False,status=Status.INVALID)
        with pytest.raises(PolicyViolation,match="irreversible"):
            c.remediate("a","COMPENSATE")
        assert c.remediate("a","ESCALATE")=="MANUAL_REVIEW"
        c.apply(c.plan(["pay"],[Option("backup","pay",((backup.id,),),1)]))
        c.observe("approval:vendor",True)
        with pytest.raises(PolicyViolation,match="freezes"):
            execute(c,"b")
        assert c.payment_report()["balances"]=={"treasury":40,"vendor":60}
        assert c.verify_history()["revision"]==c.revision

def test_direct_approval_and_policy_bypass(tmp_path):
    with RetractClient(tmp_path/"bypass.rl") as c:
        _,backup=seed(c)
        c.decide("other",[[backup]])
        p={"simulated":True}
        with pytest.raises(PolicyViolation):
            c.execute(c.authorize("generic","other",p),p)
        c.observe("approval:vendor",False) # VALID evidence, but false value.
        p=payload()
        with pytest.raises(PolicyViolation,match="counterparty"):
            c.execute(c.authorize("transfer","other",p),p)
        with pytest.raises(PolicyViolation):
            c.configure_payments(PaymentPolicy("USD",{"treasury":100,"vendor":0},70,()))
        assert not c.payment_report()["postings"]

def test_payment_demo(tmp_path):
    result=run(tmp_path/"demo.rl")
    assert result["compensation"]=="COMPENSATED"
    assert result["escalation"]=="MANUAL_REVIEW"
    assert result["irreversible_blocked"]
    assert result["after"]["balances"]=={"treasury":90000,"vendor":0,"final_vendor":10000}
    assert result["history"]["revision"]==result["recovery_revision"]

def test_legacy_api_cannot_bypass_observation_hook(tmp_path):
    from retract.store import GraphStore
    path=tmp_path/"legacy.rl"
    with RetractClient(path) as c:
        seed(c)
        execute(c,"a")
        revision=c.revision
    with GraphStore(path) as legacy:
        with pytest.raises(ValueError,match="require CausalStore"):
            legacy.observe("approval:vendor",False,Status.INVALID,expected_revision=revision)
        assert legacy.revision()==revision
    with RetractClient(path) as c:
        assert c.current("approval:vendor").version==1
        c.observe("approval:vendor",False,status=Status.INVALID)
        assert c.payment_report()["obligations"][0]["status"]=="OPEN"

def test_duplicate_commit_cannot_hide_corrupt_ledger(tmp_path):
    from retract.storage import write
    from retract.journal import HistoryError
    with RetractClient(tmp_path/"tamper.rl") as c:
        seed(c)
        p=payload()
        cert=c.authorize("a","pay",p)
        assert c.execute(cert,p)=="COMMITTED"
        c._store.worker.run(lambda conn:write(conn,"MATCH (p:LedgerPosting {account: 'vendor'}) SET p.delta = 1"))
        with pytest.raises(HistoryError):
            c.execute(cert,p)
