import json
from pathlib import Path
from retract.studio import Lab
from retract.submission_check import run
from retract.proof import read_proof,verify_native

def test_submission_acceptance(tmp_path):
    out=tmp_path/"submission"
    report=run(out)
    assert report["verified"] is True
    assert report["stale_action"]=="BLOCKED"
    assert report["selected"]==("backup-review",)
    assert report["cost"]==5
    assert len(report["preserved"])==3
    assert len(report["invalidated"])==3
    assert verify_native(out/report["graph"],read_proof(out/"proof.json"))
    assert (out/"replayed.rl").exists()

def test_focus_path_from_native_graph(tmp_path):
    lab=Lab(tmp_path)
    try:
        start=lab.command("seed")
        assert len(start["focus_path"])==4
        assert all(x["status"]=="VALID" for x in start["focus_path"])
        incident=lab.command("revoke")
        assert [x["status"] for x in incident["focus_path"]]==["REVOKED","INVALID","INVALID","INVALID"]
        assert incident["incident_statuses"]["redundant audit"]=="VALID"
        assert Path(incident["store_path"]).is_file()
        lab.command("plan")
        recovered=lab.command("apply")
        assert recovered["focus_path"][0]["name"]=="Backup approval"
        assert all(x["status"]=="VALID" for x in recovered["focus_path"])
        assert recovered["incident_statuses"]==incident["incident_statuses"]
    finally:
        lab.close()
