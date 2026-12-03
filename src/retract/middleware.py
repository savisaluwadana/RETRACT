"""Thin Python adapter for the normalized event engine, not an orchestrator."""
import asyncio
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass
from threading import get_ident, RLock
from uuid import uuid4
from .events import event,hash_json,canonical_bytes,ContractError
from .provenance import restore,fingerprint
from .certificates import Certificate
import json

@dataclass(frozen=True)
class ReadResult:
    resource_uri: str
    value: object
    version_token: str | None = None
    trust_tier: str = "native"
    query_signature: str | None = None
    revalidation: dict | None = None
    capture_content: bool = False
    projection_paths: tuple[str,...] | None = None

@dataclass(frozen=True)
class ObservedValue:
    observation_id: str
    value: object

def _owner():
    try: task=asyncio.current_task()
    except RuntimeError: task=None
    return (get_ident(),task)

def _identity(read):
    from .projections import normalize_paths,project,projected_hash
    paths=normalize_paths(read.projection_paths) if read.projection_paths is not None else None
    value=project(read.value,paths) if paths is not None else read.value
    content=projected_hash(value,paths) if paths is not None else hash_json(value)
    result={"resource_uri":read.resource_uri,"version_token":content if read.trust_tier=="snapshot" else read.version_token,
            "content_hash":content,"trust_tier":read.trust_tier,"query_signature":read.query_signature,"revalidation":read.revalidation}
    if paths is not None:
        result.update(capture_mode="projected",projection_paths=paths,content=json.loads(canonical_bytes(value)))
    elif read.capture_content:
        result.update(capture_mode="full",content=json.loads(canonical_bytes(value)))
    return result

class Middleware:
    def __init__(self,client):
        self.client=client
        self._active=ContextVar("retract_active_scope",default=None)
        self._lock=RLock()

    def _emit(self,kind,**payload):
        with self._lock:
            return self.client.ingest_event(event(kind,uuid4().hex,**payload),expected_revision=self.client.revision)

    @contextmanager
    def scope(self,scope_id=None):
        parent=self._active.get()
        if parent is not None and parent.owner!=_owner():
            # ContextVar values are inherited by spawned tasks. Never share mutable reads.
            parent=None
        scope=Scope(self,scope_id or uuid4().hex,_owner())
        self._emit("ScopeOpened",scope_id=scope.id,parent_scope_id=parent.id if parent else None)
        token=self._active.set(scope)
        try:
            yield scope
            if scope.failed:
                raise ContractError("tool read failed; scope must abort")
            self._emit("ScopeClosed",scope_id=scope.id,status="committed")
        except BaseException:
            self._emit("ScopeClosed",scope_id=scope.id,status="aborted")
            raise
        finally:
            self._active.reset(token)

    def correct(self,read,*,previous_fingerprint):
        return self._emit("ResourceChanged",previous_fingerprint=previous_fingerprint,guard_diagnostics_version="1.0",**_identity(read))

    def collection_snapshot(self,collection_uri,*,sequence,members):
        return self._emit("CollectionSnapshot",collection_uri=collection_uri,sequence=sequence,members=members)

    def collection_changed(self,collection_uri,*,sequence,member_id,value):
        return self._emit("CollectionChanged",collection_uri=collection_uri,sequence=sequence,member_id=member_id,value=value)

    def replace_output(self,decision_id,replacement_id,output,*,previous_output_revision,capture_content=False):
        payload={"decision_id":decision_id,"replacement_id":replacement_id,
                 "previous_output_revision":previous_output_revision,"output_hash":hash_json(output)}
        if capture_content: payload["content"]=output
        return self._emit("DecisionOutputReplaced",**payload)

    def resource_fingerprint(self,uri):
        return fingerprint(restore(self.client.history()).resources[uri])

    def authorize(self,decision_id,action_id,intent,*,revision_token):
        # External callers must explicitly choose a pinned graph revision.
        return self._emit("AuthorizationRequested",decision_id=decision_id,action_id=action_id,action_intent=intent,revision_token=revision_token)

    def execute(self,authorization,intent):
        if authorization.get("outcome")!="AUTHORIZED": return "BLOCKED"
        return self.client.execute(Certificate(**authorization["certificate"]),intent)

class Scope:
    def __init__(self,middleware,sid,owner):
        self.middleware=middleware; self.id=sid; self.owner=owner; self.reads=[]; self.sealed=False; self.failed=False; self.guards={}; self.handles={}

    def _check(self):
        if self.middleware._active.get() is not self or self.owner!=_owner() or self.sealed or self.failed:
            raise ContractError("no active unsealed scope owned by this task")

    def observe(self,read):
        return self.observe_ref(read).value

    def observe_ref(self,read):
        self._check()
        if not isinstance(read,ReadResult): raise TypeError("tool must return ReadResult")
        oid=uuid4().hex
        # Freeze the value before exposing it to the caller.
        data=_identity(read)
        value=json.loads(canonical_bytes(data["content"] if read.projection_paths is not None else read.value))
        self.middleware._emit("ResourceObserved",scope_id=self.id,observation_id=oid,**data)
        self.reads.append(oid)
        handle=ObservedValue(oid,value)
        self.handles[oid]=handle
        return handle

    def query_ref(self,collection_uri,*,filters):
        self._check()
        oid=uuid4().hex
        try:
            result=self.middleware._emit("QueryObserved",scope_id=self.id,observation_id=oid,collection_uri=collection_uri,filter=filters)
            handle=ObservedValue(oid,result["query_read"]["members"])
            self.reads.append(oid)
            self.handles[oid]=handle
            return handle
        except BaseException:
            self.failed=True
            raise

    def read(self,tool,*args,**kwargs):
        return self.read_ref(tool,*args,**kwargs).value

    def read_ref(self,tool,*args,**kwargs):
        self._check()
        try:
            return self.observe_ref(tool(*args,**kwargs))
        except BaseException:
            self.failed=True
            raise

    async def aread(self,tool,*args,**kwargs):
        return (await self.aread_ref(tool,*args,**kwargs)).value

    async def aread_ref(self,tool,*args,**kwargs):
        self._check()
        try:
            return self.observe_ref(await tool(*args,**kwargs))
        except BaseException:
            self.failed=True
            raise

    def consume(self,decision_id,output):
        return self.consume_ref(decision_id,output).value

    def consume_ref(self,decision_id,output,*,capture_content=False):
        self._check()
        state=restore(self.middleware.client.history())
        d=state.decisions[decision_id]
        return self.observe_ref(ReadResult("decision://"+decision_id,output,str(d["revision"]),capture_content=capture_content))

    def guard(self,observation,definition):
        self._check()
        from .guards import validate_guard
        if not isinstance(observation,ObservedValue) or self.handles.get(observation.observation_id) is not observation:
            raise ContractError("observation handle does not belong to this scope")
        guard=json.loads(canonical_bytes(definition))
        validate_guard(guard)
        self.guards.setdefault(observation.observation_id,[]).append(guard)

    def record(self,decision_id,*,action_intent,output):
        self._check()
        self.middleware._emit("DecisionRecorded",scope_id=self.id,decision_id=decision_id,action_intent=action_intent,
            dependencies=[{"observation_id":oid,"guards":self.guards.get(oid,[])} for oid in self.reads],output_hash=hash_json(output))
        self.sealed=True
