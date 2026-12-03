"""Replay and durable counterfactual databases; promotion is recovery-only."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import dataclass
from .causal_store import CausalStore
from .store import GraphStore,RevisionConflict
from .domain import Decision,Status,canonical,digest
from .certificates import Certificate
from .proof import _plan,_options
from .journal import GENESIS,HistoryError,verify_chain,checked_history
from .storage import rows,write
from .policy import PaymentPolicy

def _execute(store,event):
    body=event["body"]
    p=body["payload"]
    expected=body["revision"]-1
    kind=body["kind"]
    if store.revision()!=expected:
        raise HistoryError("unexpected replay revision")
    if kind=="observe":
        store.observe(p["key"],p["value"],Status(p["status"]),expected_revision=expected)
    elif kind in ("register","register_legacy"):
        decision=Decision(p["key"],tuple(tuple(g) for g in p["groups"]))
        if kind=="register_legacy":
            GraphStore.register(store,decision,expected_revision=expected)
        else:
            store.register(decision,expected_revision=expected)
    elif kind=="execute":
        if store.execute(Certificate(**p["certificate"]),p["payload"])!="COMMITTED":
            raise HistoryError("replayed action did not commit")
    elif kind=="configure_payments":
        store.configure_payments(PaymentPolicy(**p["policy"]),expected_revision=expected)
    elif kind=="remediate":
        store.remediate(p["action_id"],p["mode"],expected_revision=expected)
    elif kind=="provenance":
        store.provenance_event(p["event"],expected_revision=expected)
    elif kind=="recover":
        store.apply(_plan(p["plan"]),_options(p["catalog"]),expected_revision=expected)
    else:
        raise HistoryError("unknown replay command")
    # Compare the newly committed canonical event, including actual state digest.
    if store.history()[-1]!=event:
        raise HistoryError("replayed event/state differs at revision "+str(expected+1))

def replay(history,destination,*,through=None):
    """Re-execute commands into a fresh native database, verifying every revision.

    On failure the destination is left as partial diagnostic evidence; never
    silently overwrite or delete an existing database.
    """
    history=list(history)
    verify_chain(history)
    if through is None:
        through=len(history)
    if type(through) is not int or not 0<=through<=len(history):
        raise ValueError("invalid replay revision")
    path=Path(destination)
    if path.exists() or Path(str(path)+".wal").exists():
        raise FileExistsError(path)
    with CausalStore(path) as store:
        for event in history[:through]:
            _execute(store,event)
        result=store.history()
        if result!=history[:through]:
            raise HistoryError("replay prefix mismatch")
        return {"revision":through,"head":verify_chain(result),"statuses":store.snapshot().statuses()}

def verify_replay(store):
    history=store.history()
    with TemporaryDirectory() as temp:
        return replay(history,Path(temp)/"verify.rl")

@dataclass(frozen=True)
class Branch:
    path: Path
    parent_revision: int
    parent_head: str

def fork(parent,destination,*,at_revision=None):
    history=parent.history()
    revision=len(history) if at_revision is None else at_revision
    result=replay(history,destination,through=revision)
    branch=Branch(Path(destination),result["revision"],result["head"])
    with CausalStore(branch.path) as store:
        store.worker.run(lambda c:write(c,"CREATE (:BranchOrigin {revision: $revision, head: $head})",revision=branch.parent_revision,head=branch.parent_head))
    return branch

def open_branch(path):
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    with CausalStore(path) as store:
        origin=store.worker.run(lambda c:rows(c,"MATCH (b:BranchOrigin) RETURN b.revision AS revision, b.head AS head"))
        if len(origin)!=1:
            raise HistoryError("not a durable branch")
        history=store.history()
        revision=origin[0]["revision"]
        if type(revision) is not int or not 0<=revision<=len(history) or verify_chain(history[:revision])!=origin[0]["head"]:
            raise HistoryError("invalid branch origin")
        return Branch(Path(path),revision,origin[0]["head"])

def compare(parent,branch):
    if Path(branch.path).resolve()==parent.path:
        raise ValueError('branch must be a different database file')
    branch=open_branch(branch.path)
    parent_events=parent.history()
    if branch.parent_revision>len(parent_events) or verify_chain(parent_events[:branch.parent_revision])!=branch.parent_head:
        raise RevisionConflict("branch is not descended from parent history")
    with CausalStore(branch.path) as alternative:
        history=alternative.history()
        verify_replay(alternative)
        branch_status=alternative.snapshot().statuses()
    # Reconstruct the fork point, not the parent's current state.
    with TemporaryDirectory() as temp:
        baseline=replay(parent_events,Path(temp)/"base.rl",through=branch.parent_revision)["statuses"]
    keys=sorted(set(baseline)|set(branch_status))
    return {"base_revision":branch.parent_revision,"branch_revision":len(history),"parent_revision":len(parent_events),"parent_is_stale":len(parent_events)!=branch.parent_revision,
            "changes":{k:{"before":baseline.get(k),"after":branch_status.get(k)} for k in keys if baseline.get(k)!=branch_status.get(k)},
            "branch_head":verify_chain(history),"base_head":branch.parent_head}

def promote(parent,branch):
    """Only one independently verified repair after an exact current fork.

    No action, observation, arbitrary historical rewrite or multi-command
    merge is allowed. Parent revision and chain head are checked atomically
    by apply(), eliminating a check-then-write race.
    """
    if Path(branch.path).resolve()==parent.path:
        raise ValueError('branch must be a different database file')
    branch=open_branch(branch.path)
    with CausalStore(branch.path) as alternative:
        history=alternative.history()
        verify_replay(alternative)
        suffix=history[branch.parent_revision:]
        if len(suffix)!=1 or suffix[0]["body"]["kind"]!="recover":
            raise HistoryError("promotion requires exactly one recovery event")
        payload=suffix[0]["body"]["payload"]
        proof=alternative.recovery_proof(branch.parent_revision+1)
        if proof["body"]["plan"]!=payload["plan"] or proof["body"]["catalog"]!=payload["catalog"]:
            raise HistoryError("branch proof does not match recovery event")
    return parent.apply(_plan(payload["plan"]),_options(payload["catalog"]),expected_revision=branch.parent_revision,expected_history_head=branch.parent_head)

def main():
    p=argparse.ArgumentParser(description="RETRACT native history verification and replay")
    p.add_argument("--db",required=True)
    sub=p.add_subparsers(dest="command",required=True)
    sub.add_parser("verify")
    sub.add_parser("list")
    rep=sub.add_parser("replay")
    rep.add_argument("--out",required=True)
    rep.add_argument("--at",type=int)
    f=sub.add_parser("fork")
    f.add_argument("--out",required=True)
    f.add_argument("--at",type=int)
    for name in ("compare","promote"):
        cmd=sub.add_parser(name)
        cmd.add_argument("--branch",required=True)
    args=p.parse_args()
    if not Path(args.db).is_file():
        p.error("existing database required")
    with CausalStore(args.db) as parent:
        if args.command=="verify": result=verify_replay(parent)
        elif args.command=="list": result=parent.history()
        elif args.command=="replay": result=replay(parent.history(),args.out,through=args.at)
        elif args.command=="fork":
            b=fork(parent,args.out,at_revision=args.at)
            result={"path":str(b.path),"parent_revision":b.parent_revision,"parent_head":b.parent_head}
        elif args.command=="compare": result=compare(parent,open_branch(args.branch))
        else: result={"recovery_revision":promote(parent,open_branch(args.branch))}
        print(json.dumps(result,indent=2,sort_keys=True))

if __name__=="__main__":
    main()
