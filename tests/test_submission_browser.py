"""Judge-facing no-key browser path; saves viewport screenshots, not mockups."""
import os
from pathlib import Path
from threading import Thread
from http.server import ThreadingHTTPServer
import pytest
from retract.studio import Lab,handler_for
from retract.proof import verify_proof,read_proof

def test_incident_first_browser(tmp_path,monkeypatch):
    pw=pytest.importorskip("playwright.sync_api")
    for key in ("GEMINI_API_KEY","GOOGLE_API_KEY","OPENAI_API_KEY"):
        monkeypatch.delenv(key,raising=False)
    lab=Lab(tmp_path/"db")
    lab.command("seed")
    with ThreadingHTTPServer(("127.0.0.1",0),handler_for(lab,"submission-test")) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with pw.sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                try:
                    page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
                    errors=[]
                    page.on("pageerror",lambda e:errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}")
                    main=page.locator("#demo-main")
                    pw.expect(main).to_be_enabled()
                    pw.expect(main).to_have_text("Run recovery demo")
                    pw.expect(page.locator("#phase")).to_have_text("SEEDED")
                    assert page.locator("#graph svg").is_visible()
                    assert page.locator("#agent-lab").bounding_box()["y"]>page.locator(".incident-hero").bounding_box()["y"]
                    main.click()
                    pw.expect(page.locator("#demo-block")).to_have_text("BLOCKED")
                    pw.expect(page.locator("#demo-impact")).to_have_text("3 invalidated / 3 preserved")
                    pw.expect(page.locator("#demo-preserved")).to_contain_text("redundant audit")
                    pw.expect(page.locator("#incident-path .path-invalid")).to_have_count(4)
                    assert page.locator('#graph path[data-incident="true"]').count()>0
                    output=Path(os.environ.get("RETRACT_SUBMISSION_SCREENSHOT",str(tmp_path/"submission.png")))
                    output.parent.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(output.with_name("submission-incident.png")))
                    main.click()
                    pw.expect(page.locator("#demo-proof")).to_have_text("VERIFIED")
                    pw.expect(page.locator("#demo-backup")).to_have_text("COMMITTED · 5 credits")
                    pw.expect(page.locator("#demo-block")).to_have_text("BLOCKED")
                    pw.expect(page.locator("#incident-path .path-valid")).to_have_count(4)
                    pw.expect(page.locator("#valid")).to_have_text("6")
                    pw.expect(page.locator("#demo-preserved")).to_contain_text("daily reporting")
                    pw.expect(page.locator("#native-path")).to_contain_text(".rl")
                    assert Path(page.locator("#native-path").inner_text()).is_file()
                    assert page.locator('[data-command="agent-gemini"]').is_disabled()
                    assert not errors
                    page.screenshot(path=str(output))
                    page.set_viewport_size({"width":390,"height":844})
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
                    page.screenshot(path=str(output.with_name("submission-mobile.png")),full_page=True)
                    page.locator('[data-command="tamper"]').click()
                    pw.expect(page.locator("#recovery")).to_contain_text("Tamper challenge: REJECTED")
                    with page.expect_download() as dl: page.locator("#download").click()
                    path=tmp_path/"proof.json"
                    dl.value.save_as(path)
                    assert verify_proof(read_proof(path))
                    assert not errors
                finally: browser.close()
        finally:
            server.shutdown()
            thread.join()
            lab.close()
