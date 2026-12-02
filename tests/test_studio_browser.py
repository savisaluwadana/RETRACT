"""End-to-end Chromium test, opt-in via installed Playwright."""
import os
from pathlib import Path
from threading import Thread
from http.server import ThreadingHTTPServer
import pytest
from retract.studio import Lab,handler_for
from retract.proof import read_proof,verify_proof

def test_browser_challenge(tmp_path):
    playwright=pytest.importorskip("playwright.sync_api")
    lab=Lab(tmp_path/"db")
    with ThreadingHTTPServer(("127.0.0.1",0),handler_for(lab,"browser-test-token")) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with playwright.sync_playwright() as pw:
                browser=pw.chromium.launch(headless=True)
                try:
                    page=browser.new_page(viewport={"width":1440,"height":1100},accept_downloads=True)
                    errors=[]
                    page.on("pageerror",lambda error:errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{server.server_port}")
                    playwright.expect(page.locator("#phase")).to_have_text("EMPTY")
                    def step(command,phase):
                        page.locator(f'[data-command="{command}"]').click()
                        playwright.expect(page.locator("#phase")).to_have_text(phase)
                        playwright.expect(page.locator("#error")).to_be_empty()
                    step("seed","SEEDED")
                    playwright.expect(page.locator("#valid")).to_have_text("6")
                    playwright.expect(page.locator("#graph svg")).to_be_visible()
                    step("revoke","REVOKED")
                    playwright.expect(page.locator("#stale")).to_have_text("BLOCKED")
                    playwright.expect(page.locator("#invalid")).to_have_text("3")
                    step("plan","PLANNED")
                    playwright.expect(page.locator("#recovery")).to_contain_text("OPTIMAL")
                    step("apply","RECOVERED")
                    playwright.expect(page.locator("#recovery")).to_contain_text("Independent verification: PASS")
                    page.locator('[data-command="tamper"]').click()
                    playwright.expect(page.locator("#recovery")).to_contain_text("Tamper challenge: REJECTED")
                    step("commit","COMPLETED")
                    playwright.expect(page.locator("#recovery")).to_contain_text("Fresh action: COMMITTED")
                    with page.expect_download() as download:
                        page.locator("#download").click()
                    proof=tmp_path/"proof.json"
                    download.value.save_as(proof)
                    assert verify_proof(read_proof(proof))
                    page.locator("#bench").click()
                    playwright.expect(page.locator("#bench-results tbody tr")).to_have_count(6)
                    assert not errors
                    output=Path(os.environ.get("RETRACT_SCREENSHOT",str(tmp_path/"studio.png")))
                    output.parent.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(output),full_page=True)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
            lab.close()
