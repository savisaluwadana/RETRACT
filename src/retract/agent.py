"""Bounded agent integration: untrusted proposals, trusted action catalog.

Agents can select a predeclared simulated action; they cannot invent a payload,
execute callbacks, alter evidence or bypass the certificate gate.
"""
from dataclasses import dataclass
import json
from typing import Callable
from .domain import canonical, Status
from .sdk import RetractClient

@dataclass(frozen=True)
class ActionSpec:
    id: str
    decision: str
    payload_json: str

    @classmethod
    def simulated(cls,id,decision,payload):
        if not isinstance(payload,dict) or payload.get("simulated") is not True:
            raise ValueError("only explicit simulated payloads are accepted")
        if not id or not decision:
            raise ValueError("action and decision required")
        return cls(id,decision,canonical(payload))

@dataclass(frozen=True)
class AgentProposal:
    action_id: str
    certificate: object
    payload_json: str

class AgentGateway:
    def __init__(self,client:RetractClient,actions):
        self.client=client
        actions=tuple(actions)
        self.actions={a.id:a for a in actions}
        if not actions or len(self.actions)!=len(actions):
            raise ValueError("empty or duplicate action catalog")
        for a in actions:
            payload=json.loads(a.payload_json)
            if not isinstance(payload,dict) or payload.get("simulated") is not True or canonical(payload)!=a.payload_json:
                raise ValueError("invalid action payload")

    def propose(self,agent:Callable[[dict],str]):
        """Agent is passed read-only-by-copy context; only a catalog ID is returned."""
        revision,statuses=self.client.context()
        available=[{"id":a.id,"decision":a.decision,"status":statuses.get(a.decision,Status.UNKNOWN),"payload":json.loads(a.payload_json)}
                   for a in self.actions.values()]
        chosen=agent({"revision":revision,"actions":available})
        if type(chosen) is not str or chosen not in self.actions:
            raise ValueError("agent selected an unknown action")
        action=self.actions[chosen]
        certificate=self.client.authorize(action.id,action.decision,json.loads(action.payload_json),expected_revision=revision)
        return AgentProposal(action.id,certificate,action.payload_json)

    def commit(self,proposal):
        action=self.actions.get(proposal.action_id)
        if action is None or proposal.payload_json!=action.payload_json:
            raise ValueError("proposal outside trusted action catalog")
        if proposal.certificate.action_id!=action.id or proposal.certificate.decision!=action.decision:
            raise ValueError("certificate does not match catalog")
        return self.client.execute(proposal.certificate,json.loads(action.payload_json))

def deterministic_agent(context):
    valid=sorted(a["id"] for a in context["actions"] if a["status"]==Status.VALID)
    if not valid:
        raise ValueError("no valid action")
    return valid[0]
