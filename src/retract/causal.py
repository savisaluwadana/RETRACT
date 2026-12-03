"""Deterministic DAG semantics; storage-independent algorithm and reference oracle."""
from collections import defaultdict, deque
from dataclasses import dataclass
from .domain import Status, evaluate, digest

PREFIX = "decision:"

def ref(key):
    return PREFIX + key

@dataclass(frozen=True)
class Graph:
    facts: dict[str, Status]
    groups: dict[str, tuple[tuple[str, ...], ...]]

    def order(self):
        indegree = {key: 0 for key in self.groups}
        reverse = defaultdict(set)
        for key, groups in self.groups.items():
            if not groups or any(not group for group in groups):
                raise ValueError("empty justification")
            dependencies = {item for group in groups for item in group}
            for item in dependencies:
                if item.startswith(PREFIX):
                    parent = item[len(PREFIX):]
                    if parent not in self.groups:
                        raise ValueError("missing decision: " + parent)
                    indegree[key] += 1
                    reverse[parent].add(key)
                elif item not in self.facts:
                    raise ValueError("missing evidence: " + item)
        ready = deque(sorted(k for k, n in indegree.items() if n == 0))
        ordered = []
        while ready:
            key = ready.popleft()
            ordered.append(key)
            for child in sorted(reverse[key]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
        if len(ordered) != len(self.groups):
            raise ValueError("causal cycle")
        return ordered

    def statuses(self):
        values = dict(self.facts)
        for key in self.order():
            values[ref(key)] = evaluate(self.groups[key], values)
        return {key: values[ref(key)] for key in self.groups}

    def affected(self, changed):
        reverse = defaultdict(set)
        for key, groups in self.groups.items():
            for group in groups:
                for item in group:
                    reverse[item].add(key)
        queue = deque(changed)
        found = set()
        while queue:
            for child in sorted(reverse[queue.popleft()]):
                if child not in found:
                    found.add(child)
                    queue.append(ref(child))
        return found

    def incremental(self, previous, changed):
        affected = self.affected(changed)
        if set(previous) != set(self.groups):
            raise ValueError("previous snapshot does not match graph")
        values = dict(self.facts)
        values.update({ref(k): v for k, v in previous.items()})
        for key in self.order():
            if key in affected:
                values[ref(key)] = evaluate(self.groups[key], values)
        return {key: values[ref(key)] for key in self.groups}, affected

    def fingerprint(self):
        return digest({"facts": self.facts, "groups": self.groups})

def reference_statuses(graph):
    """Independent iterative depth-first oracle; no Python recursion limit.

    Unlike the production topological evaluator, this walks dependencies
    backwards from each decision, using an explicit DFS stack.
    """
    memo, visiting = {}, set()
    for root in graph.groups:
        if root in memo:
            continue
        stack=[(root,False)]
        while stack:
            key,expanded=stack.pop()
            if key in memo:
                continue
            groups=graph.groups[key]
            if not groups or any(not group for group in groups):
                raise ValueError("empty justification")
            if not expanded:
                if key in visiting:
                    raise ValueError("causal cycle")
                visiting.add(key)
                stack.append((key,True))
                dependencies={i[len(PREFIX):] for g in groups for i in g if i.startswith(PREFIX)}
                for dependency in sorted(dependencies,reverse=True):
                    if dependency in visiting:
                        raise ValueError("causal cycle")
                    if dependency not in memo:
                        stack.append((dependency,False))
                continue
            alternatives=[]
            for group in groups:
                vals=[memo[i[len(PREFIX):]] if i.startswith(PREFIX) else graph.facts[i] for i in group]
                alternatives.append(Status.INVALID if any(v==Status.INVALID for v in vals) else Status.VALID if all(v==Status.VALID for v in vals) else Status.UNKNOWN)
            memo[key]=Status.VALID if Status.VALID in alternatives else Status.UNKNOWN if Status.UNKNOWN in alternatives else Status.INVALID
            visiting.remove(key)
    return {key:memo[key] for key in graph.groups}
