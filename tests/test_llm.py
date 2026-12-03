import json
import pytest
from retract.llm import ModelAgent,ProposalError,ProviderError,ABSTAIN,_post,MAX_RESPONSE

def context():
    return {"revision":7,"actions":[{"id":"a","decision":"pay","status":"VALID","payload":{"amount_minor":100,"private":"not transmitted"}},{"id":"b","decision":"blocked","status":"INVALID","payload":{"amount_minor":1}}]}

def local(content):
    return {"done":True,"done_reason":"stop","message":{"content":content}}

def test_ollama_contract_and_data_minimization():
    calls=[]
    def transport(url,body,headers,timeout):
        calls.append((url,body,headers,timeout))
        return local('{"action_id":"a"}')
    agent=ModelAgent("ollama","test-model",transport=transport)
    assert agent(context())=="a"
    url,body,headers,timeout=calls[0]
    assert url=="http://127.0.0.1:11434/api/chat"
    assert not body["stream"] and not headers and "tools" not in body
    assert body["format"]["additionalProperties"] is False
    assert "not transmitted" not in json.dumps(body)
    assert agent.activity[0].observed_revision==7
    assert agent.activity[0].selected_action=="a"

@pytest.mark.parametrize("raw",['{"action_id":"b"}','{"action_id":"invented"}','{"action_id":"__ABSTAIN__"}','{"action_id":"a","amount":9}','{"action_id":"b","action_id":"a"}','{"action_id":NaN}','```json\n{"action_id":"a"}\n```','["a"]','{"action_id":true}'])
def test_reject_untrusted_outputs(raw):
    agent=ModelAgent("ollama","test",transport=lambda *a:local(raw))
    with pytest.raises(ProposalError):
        agent(context())
    assert agent.activity[0].selected_action is None

@pytest.mark.parametrize("response",[{"done":False},{"done":True,"done_reason":"length","message":{"content":"{}"}},{"done":True,"message":{"content":"{}","tool_calls":[{}]}}])
def test_local_incomplete_and_tool_output(response):
    agent=ModelAgent("ollama","test",transport=lambda *a:response)
    with pytest.raises(ProviderError):
        agent(context())

def test_openai_responses_contract(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY","test-secret")
    calls=[]
    def transport(url,body,headers,timeout):
        calls.append((url,body,headers))
        return {"status":"completed","output":[{"type":"reasoning"},{"type":"message","content":[{"type":"output_text","text":'{"action_id":"a"}'}]}]}
    agent=ModelAgent("openai","test",transport=transport)
    assert agent(context())=="a"
    url,body,headers=calls[0]
    assert url=="https://api.openai.com/v1/responses"
    assert headers["Authorization"]=="Bearer test-secret"
    assert body["store"] is False and "tools" not in body
    assert body["text"]["format"]["strict"] is True
    assert "test-secret" not in repr(agent.activity)

def test_missing_key_and_no_fallback(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY",raising=False)
    def fail(*_):
        pytest.fail("no network without key")
    agent=ModelAgent("openai","test",transport=fail)
    with pytest.raises(ProviderError):
        agent(context())

@pytest.mark.parametrize("content",[{"type":"refusal","refusal":"no"},{"type":"output_text","text":"{}"}])
def test_openai_refusal_or_multiple_outputs(monkeypatch,content):
    monkeypatch.setenv("OPENAI_API_KEY","test")
    response={"status":"completed","output":[{"type":"message","content":[content,content]}]}
    agent=ModelAgent("openai","test",transport=lambda *a:response)
    with pytest.raises(ProviderError):
        agent(context())

def test_real_http_transport_loopback():
    from http.server import BaseHTTPRequestHandler,HTTPServer
    from threading import Thread
    seen=[]
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            body=b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    with HTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            assert _post(f"http://127.0.0.1:{server.server_port}/test",{"x":1},{},2)=={"ok":True}
            assert seen==[{"x":1}]
        finally:
            server.shutdown()
            thread.join()

def test_transport_rejects_redirect():
    from http.server import BaseHTTPRequestHandler,HTTPServer
    from threading import Thread
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location","http://127.0.0.1:1/")
            self.end_headers()
    with HTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            with pytest.raises(ProviderError,match="redirect"):
                _post(f"http://127.0.0.1:{server.server_port}/",{},{"Authorization":"Bearer secret"},2)
        finally:
            server.shutdown()
            thread.join()
