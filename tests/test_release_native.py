from pathlib import Path
import pytest
from retract.release_bundle import build,verify,sha
from retract.domain import canonical
import json

def test_release_bundle_native_replay_and_tampering(tmp_path):
    path=tmp_path/"bundle"
    result=build(path)
    assert result["verified"] and result["files"]==8
    assert set(result["native_replay_heads"])=={"causal","agent","payments"}
    assert verify(path,result["manifest_sha256"])==result
    with pytest.raises(FileExistsError):
        build(path)
    with pytest.raises(ValueError,match="trusted digest"):
        verify(path,"0"*64)
    report=path/"payments-report.json"
    report.write_text("{}")
    with pytest.raises(ValueError,match="artifact integrity"):
        verify(path)

def test_bundle_rejects_unlisted_and_symlink(tmp_path):
    path=tmp_path/"bundle"
    build(path)
    extra=path/"extra"
    extra.write_text("unknown")
    with pytest.raises(ValueError,match="unexpected"):
        verify(path)
    extra.unlink()
    report=path/"causal-report.json"
    target=tmp_path/"report"
    report.rename(target)
    report.symlink_to(target)
    with pytest.raises(ValueError,match="artifact integrity"):
        verify(path)
