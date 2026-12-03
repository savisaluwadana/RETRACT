import pytest
from retract.studio import Lab
from retract.causal_store import CausalStore
from retract.history import open_branch

def test_native_history_and_branch_promotion(tmp_path):
    lab=Lab(tmp_path)
    try:
        lab.command("seed")
        before=lab.store.revision()
        state=lab.command("revoke")
        assert state["mission"]["journal"][-1]["kind"]=="observe"
        assert lab.mission.inspect(lab,before)["statuses"]["settlement"]=="VALID"
        assert lab.store.decision_status("settlement")=="INVALID"
        lab.command("plan")
        state=lab.command("branch-backup")
        assert state["mission"]["branches"][0]["cost"]==5
        branch=lab.mission.branches["backup-review"]["branch"]
        assert open_branch(branch.path).parent_revision==lab.store.revision()
        with CausalStore(branch.path) as c:
            assert c.decision_status("settlement")=="VALID"
        assert lab.store.decision_status("settlement")=="INVALID"
        lab.command("branch-enhanced")
        result=lab.command("promote-branch")
        assert result["phase"]=="recovered" and result["verified"]
        assert result["plan"]["cost"]==5
        assert all(b["parent_is_stale"] for b in result["mission"]["branches"])
        with pytest.raises(ValueError):
            lab.command("promote-branch")
        assert lab.command("verify-history")["mission"]["history_verification"]["revision"]==lab.store.revision()
        assert lab.command("commit")["mission"]["history_verification"] is None
    finally:
        lab.close()

def test_payment_and_agent_labs_independent(tmp_path):
    lab=Lab(tmp_path)
    try:
        lab.command("seed")
        head=lab.store.history()
        assert lab.command("finance-seed")["mission"]["finance"]["balances"]["treasury"]==65000
        assert len(lab.command("finance-revoke")["mission"]["finance"]["obligations"])==2
        assert lab.command("finance-compensate")["mission"]["finance"]["balances"]["treasury"]==90000
        state=lab.command("finance-escalate")["mission"]
        assert state["finance_outcomes"]["irreversible_attempt"]=="BLOCKED"
        assert state["finance_outcomes"]["escalation"]=="MANUAL_REVIEW"
        assert lab.command("finance-verify")["mission"]["finance_outcomes"]["history_verification"]
        a=lab.command("agent-demo")["mission"]["agent"]
        assert a["provider"]=="deterministic" and a["stale_action"]=="BLOCKED" and a["fresh_action"]=="COMMITTED"
        assert lab.store.history()==head
    finally:
        lab.close()

def test_modified_branch_cannot_promote(tmp_path):
    lab=Lab(tmp_path)
    try:
        for command in ("seed","revoke","plan","branch-backup"):
            lab.command(command)
        branch=lab.mission.branches["backup-review"]["branch"]
        head=lab.store.history()
        with CausalStore(branch.path) as child:
            child.observe("extra",True,expected_revision=child.revision())
        with pytest.raises(ValueError,match="branch changed"):
            lab.command("promote-branch")
        assert lab.store.history()==head
        lab.command("branch-backup")
        assert lab.command("promote-branch")["verified"]
    finally:
        lab.close()
