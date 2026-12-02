from concurrent.futures import ThreadPoolExecutor
import pytest
from retract.domain import Decision, Status
from retract.store import GraphStore, RevisionConflict
from retract.storage import TransactionWorker, rows, write
from retract.cli import demo

def test_native_transaction_rollback(tmp_path):
    path = str(tmp_path / "smoke.rl")
    with TransactionWorker(path) as worker:
        worker.run(lambda c: write(c, "CREATE (:Smoke {name: $name})", name="kept"))
        def fail(c):
            write(c, "CREATE (:Smoke {name: $name})", name="lost")
            raise RuntimeError("abort")
        with pytest.raises(RuntimeError):
            worker.run(fail)
    with TransactionWorker(path) as worker:
        assert worker.run(lambda c: [r["name"] for r in rows(c,"MATCH (s:Smoke) RETURN s.name AS name")]) == ["kept"]

def test_demo_and_reopen(tmp_path):
    path = tmp_path / "demo.rl"
    with GraphStore(path) as store:
        result = demo(store)
        assert result["before"] == {"primary-only": Status.VALID, "redundant": Status.VALID}
        assert result["after"] == {"primary-only": Status.INVALID, "redundant": Status.VALID}
        assert result["affected"] == ["primary-only", "redundant"]
    with GraphStore(path) as store:
        assert store.revision() == 5
        assert store.decision_status("redundant") == Status.VALID
        assert store.decision_status("primary-only") == Status.INVALID

def test_failed_registration_rolls_back(tmp_path):
    with GraphStore(tmp_path / "failure.rl") as store:
        with pytest.raises(ValueError):
            store.register(Decision("bad", (("missing",),)), expected_revision=0)
        assert store.revision() == 0

def test_concurrent_expected_revision(tmp_path):
    with GraphStore(tmp_path / "race.rl") as store:
        def attempt(i):
            try:
                store.observe(str(i), i, expected_revision=0)
                return True
            except RevisionConflict:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert sum(pool.map(attempt, range(4))) == 1
        assert store.revision() == 1

def test_unknown_evidence_status(tmp_path):
    with GraphStore(tmp_path / "unknown.rl") as store:
        evidence = store.observe("approval", None, Status.UNKNOWN, expected_revision=0)
        store.register(Decision("d", ((evidence.id,),)), expected_revision=1)
        assert store.decision_status("d") == Status.UNKNOWN
