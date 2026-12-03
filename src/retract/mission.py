"""Mission Control extensions, all backed by native Relate sessions."""
from dataclasses import asdict
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from .causal_store import CausalStore
from .domain import Decision,Status
from .history import fork,compare,replay,verify_replay
from .policy import PaymentPolicy,PolicyViolation
from .llm_demo import run as run_agent
from .agent import deterministic_agent
from .llm import ModelAgent,ProviderError,ProposalError

class Mission:
    def __init__(self,directory):
        self.directory=Path(directory)
        self.finance=None
        self.finance_phase="empty"
        self.finance_outcomes={}
        self.agent_result=None
        self.gemini_error=None
        self.gemini_model=os.environ.get("RETRACT_GEMINI_MODEL","gemini-3.8-flash")
        self.reset_causal()

    def reset_causal(self):
        self.branches={}
        self.history_verification=None

    def close(self):
        if self.finance is not None:
            self.finance.close()
            self.finance=None

    def inspect(self,lab,revision):
        if lab.store is None or lab.phase=="empty":
            raise ValueError("seed the causal challenge first")
        with TemporaryDirectory() as temp:
            return replay(lab.store.history(),Path(temp)/"inspect.rl",through=revision)

    def command(self,lab,name):
        if name=="verify-history":
            if lab.store is None or lab.phase=="empty":
                raise ValueError("seed the causal challenge first")
            self.history_verification=verify_replay(lab.store)
        elif name in ("branch-backup","branch-enhanced"):
            lab._require("planned")
            option_id={"branch-backup":"backup-review","branch-enhanced":"backup-plus-liquidity"}[name]
            option=next(o for o in lab.options if o.id==option_id)
            b=fork(lab.store,self.directory/(uuid4().hex+".rl"))
            with CausalStore(b.path) as child:
                revision,plan=child.plan(["risk review"],[option])
                child.apply(plan,[option],expected_revision=revision)
                proof=child.recovery_proof(revision+1)
            comparison=compare(lab.store,b)
            self.branches[option_id]={"branch":b,"comparison":comparison,"cost":plan.cost,"proof_digest":proof["digest"]}
        elif name=="promote-branch":
            lab._require("planned")
            entry=self.branches.get("backup-review")
            if entry is None:
                raise ValueError("create the backup branch first")
            # Only promote the verified optimal catalog choice, not an
            # arbitrary more expensive counterfactual.
            if lab.plan.status!="OPTIMAL" or tuple(lab.plan.selected)!=("backup-review",):
                raise ValueError("branch does not match the current optimal choice")
            b=entry["branch"]
            # Revalidate the original complete catalog on the parent: the
            # single-option branch proof alone does not establish global optimality.
            comparison=compare(lab.store,b)
            if comparison["parent_is_stale"]:
                raise ValueError("stale branch")
            if comparison["branch_head"]!=entry["comparison"]["branch_head"] or comparison["branch_revision"]!=b.parent_revision+1:
                raise ValueError("branch changed after comparison; recreate it")
            # Promote through the complete-catalog parent plan atomically.
            revision=lab.store.apply(lab.plan,lab.options,expected_revision=b.parent_revision,expected_history_head=b.parent_head)
            lab.proof=lab.store.recovery_proof(revision)
            lab.phase="recovered"
            lab._event("Verified optimal branch promoted using complete candidate catalog")
        elif name=="finance-seed":
            self.seed_finance()
        elif name=="finance-revoke":
            self.revoke_finance()
        elif name=="finance-compensate":
            self._finance_require("revoked")
            if "compensation" in self.finance_outcomes:
                raise ValueError("already compensated")
            self.finance_outcomes["compensation"]=self.finance.remediate("reversible-001","COMPENSATE",expected_revision=self.finance.revision())
        elif name=="finance-escalate":
            self._finance_require("revoked")
            if "escalation" in self.finance_outcomes:
                raise ValueError("already escalated")
            try:
                self.finance.remediate("irreversible-001","COMPENSATE",expected_revision=self.finance.revision())
            except PolicyViolation:
                self.finance_outcomes["irreversible_attempt"]="BLOCKED"
            else:
                raise RuntimeError("irreversible transfer was compensated")
            self.finance_outcomes["escalation"]=self.finance.remediate("irreversible-001","ESCALATE",expected_revision=self.finance.revision())
        elif name=="finance-verify":
            if self.finance is None:
                raise ValueError("seed the payment sandbox first")
            self.finance_outcomes["history_verification"]=verify_replay(self.finance)
        elif name=="agent-demo":
            self.gemini_error=None
            self.agent_result=run_agent(self.directory/(uuid4().hex+".rl"),deterministic_agent)
        elif name=="agent-gemini":
            self.agent_result=None
            self.gemini_error=None
            try:
                agent=ModelAgent("gemini",self.gemini_model,timeout=90)
                self.agent_result=run_agent(self.directory/(uuid4().hex+".rl"),agent)
            except (ProviderError,ProposalError,ValueError) as exc:
                self.gemini_error=str(exc)
                raise ValueError("Gemini challenge failed: "+str(exc)) from None
        else:
            raise ValueError("unknown command")

    def _finance_require(self,phase):
        if self.finance is None or self.finance_phase!=phase:
            raise ValueError("payment operation requires phase "+phase)

    def seed_finance(self):
        self.close()
        self.finance_phase="empty"
        self.finance_outcomes={}
        self.finance=CausalStore(self.directory/(uuid4().hex+".rl"))
        c=self.finance
        c.configure_payments(PaymentPolicy("USD",{"treasury":100000,"vendor":0,"final_vendor":0},50000,("vendor",)),expected_revision=c.revision())
        for dest,action,amount in (("vendor","reversible-001",25000),("final_vendor","irreversible-001",10000)):
            e=c.observe("approval:"+dest,True,expected_revision=c.revision())
            c.register(Decision("pay:"+dest,((e.id,),)),expected_revision=c.revision())
            payload={"simulated":True,"currency":"USD","source":"treasury","destination":dest,"amount_minor":amount}
            if c.execute(c.certificate(action,"pay:"+dest,payload),payload)!="COMMITTED":
                raise RuntimeError("seed transfer did not commit")
        self.finance_phase="seeded"

    def revoke_finance(self):
        self._finance_require("seeded")
        for dest in ("vendor","final_vendor"):
            self.finance.observe("approval:"+dest,False,Status.INVALID,expected_revision=self.finance.revision())
        self.finance_phase="revoked"

    def state(self,lab):
        journal=lab.store.history() if lab.store is not None and lab.phase!="empty" else []
        revision=len(journal)
        branches=[]
        for name,entry in sorted(self.branches.items()):
            comp=dict(entry["comparison"])
            comp["parent_revision"]=revision
            comp["parent_is_stale"]=revision!=comp["base_revision"]
            branches.append({"name":name,"cost":entry["cost"],"proof_digest":entry["proof_digest"],**comp})
        verification=self.history_verification
        if verification and verification["revision"]!=revision:
            verification=None
        finance=self.finance.payment_report() if self.finance is not None and self.finance_phase!="empty" else None
        outcomes=dict(self.finance_outcomes)
        if finance and outcomes.get("history_verification") and outcomes["history_verification"]["revision"]!=self.finance.revision():
            outcomes.pop("history_verification")
        return {"journal":[{"revision":e["body"]["revision"],"kind":e["body"]["kind"],"hash":e["hash"],"state_digest":e["body"]["state_digest"]} for e in journal],
                "history_verification":verification,"branches":branches,
                "finance_phase":self.finance_phase,"finance":finance,"finance_outcomes":outcomes,
                "agent":self.agent_result,"gemini":{"agent_name":"RETRACT Recovery Agent","model":self.gemini_model,"configured":bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")),"error":self.gemini_error}}
