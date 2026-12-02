"""Immutable evidence and explicit disjunctive justification groups."""
from dataclasses import dataclass
from enum import StrEnum
import json
import hashlib

class Status(StrEnum):
    VALID = "VALID"
    INVALID = "INVALID"
    UNKNOWN = "UNKNOWN"

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()

@dataclass(frozen=True)
class Evidence:
    key: str
    version: int
    value_json: str
    status: Status

    @property
    def id(self):
        return digest([self.key, self.version])

@dataclass(frozen=True)
class Decision:
    key: str
    groups: tuple[tuple[str, ...], ...]

    def __post_init__(self):
        if not self.key or not self.groups or any(not group for group in self.groups):
            raise ValueError("decision requires a key and nonempty justification groups")
        if any(len(set(group)) != len(group) for group in self.groups):
            raise ValueError("duplicate evidence within a justification")

def evaluate(groups, statuses):
    """Strong Kleene OR-of-ANDs; unknown input never authorizes execution."""
    if not groups or any(not group for group in groups):
        raise ValueError("empty justification")
    unknown = False
    for group in groups:
        values = [statuses.get(key, Status.UNKNOWN) for key in group]
        if all(value == Status.VALID for value in values):
            return Status.VALID
        if Status.INVALID not in values:
            unknown = True
    return Status.UNKNOWN if unknown else Status.INVALID
