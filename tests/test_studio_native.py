import json
from threading import Thread
from urllib.request import urlopen,Request
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import pytest
from retract.studio import Lab,handler_for
from retract.proof import verify_proof

def test_studio_lifecycle(tmp_path):
    lab=Lab(tmp_path)
    try:
        assert lab.state()["phase"]=="empty"
        assert lab.command("seed")["phase"]=="seeded"
        original=lab.path
        with pytest.raises(ValueError): lab.command("apply")
        incident=lab.command("revoke")
        assert incident["stale_action"]=="BLOCKED"
        assert incident["statuses"]["redundant audit"]=="VALID"
        assert incident["statuses"]["settlement"]=="INVALID"
        plan=lab.command("plan")["plan"]
        assert plan["cost"]==5 and plan["status"]=="OPTIMAL"
        recovered=lab.command("apply")
        assert recovered["verified"] and verify_proof(lab.proof)
        assert all(s=="VALID" for s in recovered["statuses"].values())
        assert lab.command("tamper")["tampered_verified"] is False
        assert lab.command("commit")["fresh_action"]=="COMMITTED"
        lab.command("seed")
        assert original.exists() and lab.path!=original
    finally:
        lab.close()

def test_local_http_gate(tmp_path):
    lab=Lab(tmp_path)
    with ThreadingHTTPServer(("127.0.0.1",0),handler_for(lab,"test-token")) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        root=f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(root+"/") as response:
                assert b"Intelligence that can recover" in response.read()
            with urlopen(root+"/api/state") as response:
                assert json.load(response)["state"]["phase"]=="empty"
            with pytest.raises(HTTPError) as error:
                urlopen(Request(root+"/api/command/seed",method="POST"))
            assert error.value.code==403
            with urlopen(Request(root+"/api/command/seed",method="POST",headers={"X-Retract-Token":"test-token"})) as response:
                assert json.load(response)["phase"]=="seeded"
        finally:
            server.shutdown()
            thread.join()
            lab.close()
