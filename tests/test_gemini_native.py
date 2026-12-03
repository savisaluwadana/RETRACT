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
