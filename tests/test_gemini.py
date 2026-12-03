import json
import subprocess
import sys
import pytest
from retract.llm import ModelAgent,ProviderError,ProposalError

def context():
    return {"revision":2,"actions":[{"id":"safe","decision":"payment","status":"VALID","payload":{"amount_minor":100,"private":"omit"}},{"id":"bad","decision":"invalid","status":"INVALID","payload":{}}]}

def response(text='{"action_id":"safe"}'):
    return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"thought":True,"text":"private thought"},{"text":text}]}}]}

def test_gemini_contract(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY","synthetic-secret")
    calls=[]
    def transport(url,body,headers,timeout):
        calls.append((url,body,headers))
        return response()
    a=ModelAgent("gemini","gemini-3.8-flash",transport=transport)
    assert a(context())=="safe"
    url,body,headers=calls[0]
    assert url=="https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert headers=={"x-goog-api-key":"synthetic-secret"}
    assert body["generationConfig"]["responseMimeType"]=="application/json"
    assert "tools" not in body and "omit" not in json.dumps(body)
    assert "synthetic-secret" not in repr(a.activity)

@pytest.mark.parametrize("raw",['{"action_id":"bad"}','{"action_id":"invented"}','{"action_id":"safe","extra":1}','{"action_id":"bad","action_id":"safe"}'])
def test_gemini_invalid_selection(monkeypatch,raw):
    monkeypatch.setenv("GEMINI_API_KEY","test")
    a=ModelAgent("gemini","gemini-3.8-flash",transport=lambda *a:response(raw))
    with pytest.raises(ProposalError):
        a(context())

@pytest.mark.parametrize("result",[{},{"candidates":[]},{"candidates":[{"finishReason":"MAX_TOKENS"}]},{"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{}}]}}]}])
def test_gemini_fail_closed(monkeypatch,result):
    monkeypatch.setenv("GEMINI_API_KEY","test")
    a=ModelAgent("gemini","gemini-3.8-flash",transport=lambda *a:result)
    with pytest.raises(ProviderError):
        a(context())

def test_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY",raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY",raising=False)
    a=ModelAgent("gemini","gemini-3.8-flash",transport=lambda *a:pytest.fail("unexpected network"))
    with pytest.raises(ProviderError,match="GEMINI_API_KEY"):
        a(context())

def test_model_path_rejected():
    with pytest.raises(ValueError):
        ModelAgent("gemini","../../other")

@pytest.mark.parametrize("module",["retract.proof","retract.history","retract.llm_demo"])
def test_cli_no_eager_import_warning(module):
    result=subprocess.run([sys.executable,"-m",module,"--help"],capture_output=True,text=True)
    assert result.returncode==0
    assert "RuntimeWarning" not in result.stderr
