"""Native browser acceptance for the integrated Mission Control extensions."""
import os
from pathlib import Path
from threading import Thread
from http.server import ThreadingHTTPServer
import pytest
from retract.studio import Lab,handler_for

def test_mission_control_browser(tmp_path):
    pw=pytest.importorskip("playwright.sync_api")
    lab=Lab(tmp_path/"data")
    with ThreadingHTTPServer(("127.0.0.1",0),handler_for(lab,"mission-test-token")) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with pw.sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                try:
                    page=browser.new_page(viewport={"width":1440,"height":1100})
                    errors=[]
                    page.on("pageerror",lambda e:errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}")
                    def click(name,selector,expected):
                        page.locator(f'[data-command="{name}"]').click()
                        pw.expect(page.locator(selector)).to_contain_text(expected,timeout=30000)
                        pw.expect(page.locator("#error")).to_be_empty()
                    click("seed","#phase","SEEDED")
                    click("revoke","#phase","REVOKED")
                    page.locator("#history-revision").select_option("10")
                    page.locator("#inspect-history").click()
                    pw.expect(page.locator("#historical-result")).to_contain_text("settlement: VALID")
                    click("plan","#phase","PLANNED")
                    click("branch-backup","#branches","backup-review")
                    click("branch-enhanced","#branches","backup-plus-liquidity")
                    click("promote-branch","#phase","RECOVERED")
                    click("verify-history","#history-verification","PASS")
                    click("finance-seed","#finance","$650.00")
                    click("finance-revoke","#finance","OPEN")
                    click("finance-compensate","#finance","$900.00")
                    click("finance-escalate","#finance","MANUAL_REVIEW")
                    click("finance-verify","#finance","Native replay: PASS")
                    click("agent-demo","#agent-result","Fresh action: COMMITTED")
                    pw.expect(page.locator("#agent-result")).to_contain_text("Stale action: BLOCKED")
                    assert not errors
                    output=Path(os.environ.get("RETRACT_MISSION_SCREENSHOT",str(tmp_path/"mission.png")))
                    page.screenshot(path=str(output),full_page=True)
                    page.set_viewport_size({"width":390,"height":844})
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
                    page.screenshot(path=str(output.with_name("mission-mobile.png")),full_page=True)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
            lab.close()
