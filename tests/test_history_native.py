from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import pytest
from retract import RetractClient,Status,Option,decision_ref,RevisionConflict
from retract.causal_store import CausalStore
from retract.store import GraphStore
from retract.history import replay,open_branch,verify_replay
from retract.journal import HistoryError,verify_chain
from retract.storage import write
from retract.domain import digest,canonical

def seed(client):
    primary=client.observe("primary",True)
    backup=client.observe("backup",True)
    client.decide("risk",[[primary]])
    client.decide("pay",[[decision_ref("risk")]])
    client.decide("audit",[[primary],[backup]])
    cert=client.authorize("action","pay",{"simulated":True})
    client.observe("primary",False,status=Status.INVALID)
    assert client.execute(cert,{"simulated":True})=="BLOCKED"
    return [Option("backup","risk",((backup.id,),),5)]

def test_replay_every_revision_and_reopen(tmp_path):
    path=tmp_path/"main.rl"
    with RetractClient(path) as c:
        opts=seed(c)
        c.apply(c.plan(["risk"],opts))
        cert=c.authorize("action","pay",{"simulated":True})
        assert c.execute(cert,{"simulated":True})=="COMMITTED"
        assert c.execute(cert,{"simulated":True})=="ALREADY_COMMITTED"
        original=c.history()
        assert len(original)==c.revision==8
        for rev in range(9):
            result=replay(original,tmp_path/f"r{rev}.rl",through=rev)
            assert result["revision"]==rev
            assert result["head"]==verify_chain(original[:rev])
        assert c.verify_history()["head"]==original[-1]["hash"]
    with RetractClient(path) as c:
        assert c.history()==original
        assert c.verify_history()["statuses"]["pay"]==Status.VALID
        assert c.execute(cert,{"simulated":True})=="ALREADY_COMMITTED"

def test_branch_comparison_and_promotion(tmp_path):
    with RetractClient(tmp_path/"main.rl") as parent:
        opts=seed(parent)
        history=parent.history()
        branch=parent.fork(tmp_path/"branch.rl")
        with RetractClient(branch.path) as child:
            child.apply(child.plan(["risk"],opts))
            assert child.statuses()["pay"]==Status.VALID
        assert parent.history()==history
        assert parent.statuses()["pay"]==Status.INVALID
        reopened=open_branch(branch.path)
        comparison=parent.compare_branch(reopened)
        assert comparison["changes"]["pay"]=={"before":Status.INVALID,"after":Status.VALID}
        assert not comparison["parent_is_stale"]
        assert parent.promote_branch(reopened)==7
        assert parent.statuses()["pay"]==Status.VALID
        with pytest.raises(RevisionConflict):
            parent.promote_branch(reopened)

def test_historical_branch_and_stale_promotion(tmp_path):
    with RetractClient(tmp_path/"main.rl") as parent:
        opts=seed(parent)
        historical=parent.fork(tmp_path/"historical.rl",at_revision=5)
        with RetractClient(historical.path) as child:
            assert child.statuses()["pay"]==Status.VALID
            child.apply(child.plan(["risk"],opts))
        assert parent.compare_branch(historical)["parent_is_stale"]
        with pytest.raises(RevisionConflict):
            parent.promote_branch(historical)
        branch=parent.fork(tmp_path/"branch.rl")
        with RetractClient(branch.path) as child:
            child.apply(child.plan(["risk"],opts))
        parent.observe("new",True)
        with pytest.raises(RevisionConflict):
            parent.promote_branch(branch)

def test_arbitrary_branch_mutations_cannot_promote(tmp_path):
    with RetractClient(tmp_path/"main.rl") as parent:
        seed(parent)
        branch=parent.fork(tmp_path/"branch.rl")
        with RetractClient(branch.path) as child:
            child.observe("invented",True)
        with pytest.raises(HistoryError,match="exactly one"):
            parent.promote_branch(branch)

def test_unrelated_history_cannot_promote(tmp_path):
    with RetractClient(tmp_path/"one.rl") as first:
        opts=seed(first)
        branch=first.fork(tmp_path/"branch.rl")
        with RetractClient(branch.path) as child:
            child.apply(child.plan(["risk"],opts))
    with RetractClient(tmp_path/"two.rl") as other:
        # Same logical graph statuses and revision, different fact value.
        other.observe("primary","different")
        backup=other.observe("backup",True)
        other.decide("risk",[[other.current("primary")]])
        other.decide("pay",[[decision_ref("risk")]])
        other.decide("audit",[[other.current("primary")],[backup]])
        other.observe("primary",False,status=Status.INVALID)
        with pytest.raises(RevisionConflict):
            other.promote_branch(branch)

def test_tampered_live_state_and_rehashed_command(tmp_path):
    path=tmp_path/"main.rl"
    with RetractClient(path) as c:
        c.observe("fact",1)
        history=c.history()
        forged=deepcopy(history)
        forged[0]["body"]["payload"]["value"]=2
        forged[0]["hash"]=digest(forged[0]["body"])
        verify_chain(forged)
        with pytest.raises(HistoryError,match="differs"):
            replay(forged,tmp_path/"forged.rl")
        c._store.worker.run(lambda conn:write(conn,"MATCH (v:FactVersion) SET v.value_json = $value",value="2"))
        with pytest.raises(HistoryError,match="live modeled state"):
            c.history()
        with pytest.raises(HistoryError,match="live modeled state"):
            c.observe("new",True)
        assert c.revision==1

def test_chain_tampering_and_failed_commands(tmp_path):
    with RetractClient(tmp_path/"main.rl") as c:
        c.observe("fact",True)
        original=c.history()
        with pytest.raises(ValueError):
            c.decide("bad",[["missing"]])
        assert c.history()==original
        bad=deepcopy(original)
        bad[0]["body"]["payload"]["value"]=False
        with pytest.raises(HistoryError):
            verify_chain(bad)
        with pytest.raises(FileExistsError):
            replay(original,tmp_path/"main.rl")

def test_promotion_race(tmp_path):
    with RetractClient(tmp_path/"main.rl") as parent:
        opts=seed(parent)
        branch=parent.fork(tmp_path/"branch.rl")
        with RetractClient(branch.path) as child:
            child.apply(child.plan(["risk"],opts))
        # Directly exercise the atomic parent apply gate; two attempts share
        # exactly one expected revision and history head.
        with RetractClient(branch.path) as child:
            event=child.history()[-1]
        from retract.proof import _plan,_options
        payload=event["body"]["payload"]
        def attempt(_):
            try:
                parent._store.apply(_plan(payload["plan"]),_options(payload["catalog"]),expected_revision=branch.parent_revision,expected_history_head=branch.parent_head)
                return True
            except RevisionConflict:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sum(pool.map(attempt,range(2)))==1
        assert parent.verify_history()["revision"]==7

def test_legacy_register_replays(tmp_path):
    from retract.domain import Decision
    with GraphStore(tmp_path/"legacy-api.rl") as store:
        e=store.observe("a",True,expected_revision=0)
        store.register(Decision("d",((e.id,),)),expected_revision=1)
    with CausalStore(tmp_path/"legacy-api.rl") as store:
        assert verify_replay(store)["statuses"]=={"d":Status.VALID}

def test_pre_journal_database_readable_but_not_mutable(tmp_path):
    with CausalStore(tmp_path/"legacy.rl") as store:
        store.worker.run(lambda c:write(c,"MATCH (m:Metadata) SET m.revision = 1"))
        assert store.revision()==1
        with pytest.raises(HistoryError):
            store.observe("new",True,expected_revision=1)
        assert store.revision()==1

def test_abrupt_process_exit_preserves_committed_journal(tmp_path):
    import subprocess
    import sys
    path=tmp_path/"crash.rl"
    code="""import os,sys
from retract import RetractClient
client=RetractClient(sys.argv[1])
client.observe("committed", True)
os._exit(0)
"""
    subprocess.run([sys.executable,"-c",code,str(path)],check=True,timeout=30)
    with RetractClient(path) as client:
        assert client.current("committed").version==1
        assert client.verify_history()["revision"]==1

def test_abrupt_exit_inside_uncommitted_transaction(tmp_path):
    import subprocess
    import sys
    path=tmp_path/"crash-rollback.rl"
    with RetractClient(path) as client:
        client.observe("committed",True)
        original=client.history()
    code="""import os,sys
from retract.causal_store import CausalStore
from retract.storage import write
store=CausalStore(sys.argv[1])
def interrupted(c):
    write(c, "MATCH (m:Metadata) SET m.revision = 2")
    write(c, "CREATE (:Fact {key: 'uncommitted'})")
    os._exit(0)
store.worker.run(interrupted)
"""
    subprocess.run([sys.executable,"-c",code,str(path)],check=True,timeout=30)
    with RetractClient(path) as client:
        assert client.history()==original
        assert client.verify_history()["revision"]==1
        with pytest.raises(KeyError):
            client.current("uncommitted")
