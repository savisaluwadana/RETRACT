import pytest
from retract.studio import Lab
from retract.llm import ModelAgent

def test_mission_gemini_native(monkeypatch,tmp_path):
    import retract.mission as mission
    monkeypatch.setenv("GEMINI_API_KEY","synthetic-secret")
    def factory(provider,model,**kwargs):
        return ModelAgent(provider,model,transport=lambda *a:{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"action_id":"standard"}'}]}}]})
    monkeypatch.setattr(mission,"ModelAgent",factory)
    lab=Lab(tmp_path)
    try:
        state=lab.state()
        assert state["mission"]["gemini"]["configured"]
        result=lab.command("agent-gemini")["mission"]
        assert result["agent"]["provider"]=="gemini"
        assert result["agent"]["stale_action"]=="BLOCKED"
        assert result["agent"]["fresh_action"]=="COMMITTED"
        assert len(result["agent"]["activity"])==2
        assert "synthetic-secret" not in repr(result)
    finally:
        lab.close()

def test_mission_gemini_no_key(monkeypatch,tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY",raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY",raising=False)
    lab=Lab(tmp_path)
    try:
        assert not lab.state()["mission"]["gemini"]["configured"]
        with pytest.raises(ValueError,match="GEMINI_API_KEY"):
            lab.command("agent-gemini")
        state=lab.state()["mission"]
        assert state["agent"] is None
        assert state["gemini"]["error"]
    finally:
        lab.close()


def test_top_runtime_browser(monkeypatch,tmp_path):
    from threading import Thread
    from http.server import ThreadingHTTPServer
    from retract.studio import handler_for
    import retract.mission as mission
    pw=pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("GEMINI_API_KEY","not-a-real-key")
    monkeypatch.delenv("RETRACT_GEMINI_MODEL",raising=False)
    def factory(provider,model,**kwargs):
        return ModelAgent(provider,model,transport=lambda *a:{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":'{"action_id":"standard"}'}]}}]})
    monkeypatch.setattr(mission,"ModelAgent",factory)
    lab=Lab(tmp_path/"data")
    with ThreadingHTTPServer(("127.0.0.1",0),handler_for(lab,"gemini-test")) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with pw.sync_playwright() as p:
                browser=p.chromium.launch(headless=True)
                try:
                    page=browser.new_page(viewport={"width":1440,"height":1000})
                    errors=[]
                    page.on("pageerror",lambda e:errors.append(str(e)))
                    page.goto(f"http://127.0.0.1:{server.server_port}")
                    pw.expect(page.locator("#gemini-status")).to_have_text("Key configured · not yet tested")
                    pw.expect(page.locator("#gemini-model")).to_have_text("gemini-3.8-flash")
                    assert page.evaluate("getComputedStyle(document.body).backgroundColor")=="rgb(9, 9, 11)"
                    page.locator('[data-command="agent-gemini"]').click()
                    pw.expect(page.locator("#gemini-status")).to_have_text("Live challenge completed",timeout=30000)
                    pw.expect(page.locator("#agent-result")).to_contain_text("Fresh action: COMMITTED")
                    pw.expect(page.locator("#agent-result")).to_contain_text("Stale action: BLOCKED")
                    pw.expect(page.locator("#agent-result")).to_contain_text("Provider: gemini")
                    assert "not-a-real-key" not in page.content()
                    page.set_viewport_size({"width":390,"height":844})
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
                    assert not errors
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()
            lab.close()
