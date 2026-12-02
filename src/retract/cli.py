"""Deterministic native graph smoke demo."""
import argparse
import json
from .domain import Decision, Status
from .store import GraphStore

def demo(store):
    if store.revision() != 0:
        raise ValueError("demo requires a fresh database")
    primary = store.observe("primary.approval", True, expected_revision=0)
    backup = store.observe("backup.approval", True, expected_revision=1)
    store.register(Decision("primary-only", ((primary.id,),)), expected_revision=2)
    store.register(Decision("redundant", ((primary.id,), (backup.id,))), expected_revision=3)
    before = {k: store.decision_status(k) for k in ("primary-only", "redundant")}
    store.observe("primary.approval", False, Status.INVALID, expected_revision=4)
    after = {k: store.decision_status(k) for k in before}
    return {"before": before, "after": after, "affected": store.impacted(primary.id), "revision": store.revision()}

def main():
    p = argparse.ArgumentParser(prog="retract")
    p.add_argument("--db", default="execution.rl")
    p.add_argument("command", choices=["init", "demo"])
    args = p.parse_args()
    with GraphStore(args.db) as store:
        result = demo(store) if args.command == "demo" else {"revision": store.revision()}
        print(json.dumps(result, sort_keys=True, indent=2))

if __name__ == "__main__":
    main()
