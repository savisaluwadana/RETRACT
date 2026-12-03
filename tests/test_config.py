import pytest
from retract.config import load_local_env

def test_env_literals_and_precedence(tmp_path):
    path=tmp_path/".env"
    path.write_text('# config\nGEMINI_API_KEY="file-secret"\nRETRACT_GEMINI_MODEL=gemini-3.8-flash\nUNRELATED=ignored\nOPENAI_API_KEY=\'literal$HOME\'\n')
    env={"GEMINI_API_KEY":"existing"}
    load_local_env(path,environ=env)
    assert env=={"GEMINI_API_KEY":"existing","RETRACT_GEMINI_MODEL":"gemini-3.8-flash","OPENAI_API_KEY":"literal$HOME"}

def test_missing_file(tmp_path):
    env={}
    load_local_env(tmp_path/".env",environ=env)
    assert env=={}

@pytest.mark.parametrize("text",["GEMINI_API_KEY=secret\nGEMINI_API_KEY=other","GEMINI_API_KEY='secret","secret without assignment"])
def test_malformed_config_does_not_leak_or_partially_load(tmp_path,text):
    path=tmp_path/".env"
    path.write_text(text)
    env={}
    with pytest.raises(ValueError) as error:
        load_local_env(path,environ=env)
    assert "secret" not in str(error.value)
    assert env=={}

def test_no_parent_search(tmp_path,monkeypatch):
    (tmp_path/".env").write_text("GEMINI_API_KEY=secret")
    child=tmp_path/"child"
    child.mkdir()
    monkeypatch.chdir(child)
    env={}
    load_local_env(environ=env)
    assert env=={}
