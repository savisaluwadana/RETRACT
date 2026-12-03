"""Finite, explicit recovery catalog; no LLM inference or external side effects."""
from dataclasses import dataclass
from itertools import product
from math import prod
from .causal import Graph, reference_statuses
from .domain import Status, digest

@dataclass(frozen=True)
class Option:
    id: str
    decision: str
    groups: tuple[tuple[str, ...], ...]
    cost: int

@dataclass(frozen=True)
class Plan:
    graph_digest: str
    catalog_digest: str
    targets: tuple[str, ...]
    selected: tuple[str, ...]
    cost: int | None
    status: str
    explored: int

def _catalog(graph, targets, options):
    targets = tuple(sorted(set(targets)))
    if not targets or any(k not in graph.groups for k in targets):
        raise ValueError("unknown or empty recovery targets")
    if len({o.id for o in options}) != len(options):
        raise ValueError("duplicate option IDs")
    grouped = {key: [] for key in targets}
    for o in options:
        if o.decision not in grouped or type(o.cost) is not int or o.cost < 0 or type(o.id) is not str or not o.id or not o.groups or any(not g or any(type(i) is not str or not i for i in g) or len(set(g))!=len(g) for g in o.groups):
            raise ValueError("invalid recovery option")
        grouped[o.decision].append(o)
    ordered = [sorted(grouped[k], key=lambda o: o.id) for k in targets]
    fingerprint = digest([{"id": o.id, "decision": o.decision, "groups": o.groups, "cost": o.cost} for o in sorted(options, key=lambda o: o.id)])
    return targets, ordered, fingerprint

def apply_options(graph, selected):
    groups = dict(graph.groups)
    for option in selected:
        groups[option.decision] = option.groups
    return Graph(dict(graph.facts), groups)

def _required(graph, targets):
    # Preserve every previously valid decision as well as the explicit targets.
    return set(targets) | {k for k, v in graph.statuses().items() if v == Status.VALID}

def optimize(graph, targets, options, limit=10000):
    if type(limit) is not int or limit < 1:
        raise ValueError("positive search budget required")
    options=tuple(options)
    targets, grouped, fingerprint = _catalog(graph, targets, options)
    required = _required(graph, targets)
    total = prod(map(len, grouped))
    best, explored = None, 0
    for combination in product(*grouped):
        if explored >= limit:
            break
        explored += 1
        candidate = apply_options(graph, combination)
        try:
            values = candidate.statuses()
        except ValueError:
            continue
        if any(values[k] != Status.VALID for k in required):
            continue
        rank = (sum(o.cost for o in combination), tuple(o.id for o in combination))
        if best is None or rank < best:
            best = rank
    complete = explored == total
    status = ("OPTIMAL" if complete else "FEASIBLE") if best is not None else ("INFEASIBLE" if complete else "UNKNOWN")
    return Plan(graph.fingerprint(), fingerprint, targets, best[1] if best else (), best[0] if best else None, status, explored)

def verify(graph, plan, options, max_combinations=10000):
    """Verify candidate independently, and re-enumerate any optimality claim.

    Only verifies the declared finite catalog, not real-world completeness.
    """
    try:
        options=tuple(options)
        targets, grouped, fingerprint = _catalog(graph, plan.targets, options)
        if plan.graph_digest != graph.fingerprint() or plan.catalog_digest != fingerprint:
            return False
        if plan.status not in ("FEASIBLE", "OPTIMAL") or type(plan.cost) is not int or plan.cost<0 or type(plan.explored) is not int or plan.explored<1:
            return False
        if plan.explored>prod(map(len,grouped)) or (plan.status=="OPTIMAL" and plan.explored!=prod(map(len,grouped))):
            return False
        by_id = {o.id: o for o in options}
        selected = [by_id[i] for i in plan.selected]
        if tuple(o.decision for o in selected) != targets or sum(o.cost for o in selected) != plan.cost:
            return False
        required = set(targets) | {k for k,v in reference_statuses(graph).items() if v == Status.VALID}
        candidate = reference_statuses(apply_options(graph, selected))
        if any(candidate[k] != Status.VALID for k in required):
            return False
        if plan.status == "OPTIMAL":
            if prod(map(len, grouped)) > max_combinations:
                return False
            for combo in product(*grouped):
                if sum(o.cost for o in combo) >= plan.cost:
                    continue
                try:
                    values = reference_statuses(apply_options(graph, combo))
                except (ValueError, KeyError):
                    continue
                if all(values[k] == Status.VALID for k in required):
                    return False
        return True
    except (KeyError, TypeError, ValueError, RecursionError):
        return False
