"""Seeded algorithm benchmark; excludes native store IO, reported separately."""
import argparse
import json
import random
from time import perf_counter_ns
from .causal import Graph, ref, reference_statuses
from .domain import Status

def generate(size, seed):
    if size < 10:
        raise ValueError("size must be at least 10")
    rng = random.Random(seed)
    facts = {f"f{i}": Status.VALID for i in range(20)}
    groups = {}
    # Independent chains, each rooted in its own fact; sparse changes affect
    # a single chain. A dense mutation across all roots affects every chain.
    for i in range(size):
        root = i % 20
        dependencies = (f"f{root}",) if i < 20 else (ref(f"d{i-20}"),)
        # Keep the chains bounded for the recursive oracle, even at 10000 nodes.
        if i >= 20 and (i // 20) % 10 == 0:
            dependencies = (f"f{root}",)
        groups[f"d{i}"] = (dependencies,)
    return Graph(facts, groups), rng.randrange(20)

def measure(size, seed, dense=False):
    before, root = generate(size, seed)
    old = before.statuses()
    changed = list(before.facts) if dense else [f"f{root}"]
    after = Graph({**before.facts, **{k: Status.INVALID for k in changed}}, before.groups)
    t = perf_counter_ns()
    values, affected = after.incremental(old, changed)
    incremental_ns = perf_counter_ns()-t
    t = perf_counter_ns()
    full = after.statuses()
    full_ns = perf_counter_ns()-t
    oracle = reference_statuses(after)
    if not values == full == oracle:
        raise AssertionError("incremental result disagrees with reference")
    return {"seed":seed,"size":size,"workload":"dense" if dense else "sparse","affected":len(affected),"decision_evaluations_incremental":len(affected),"decision_evaluations_full":size,"reduction":1-len(affected)/size,"incremental_ns":incremental_ns,"full_ns":full_ns,"correct":True}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--sizes", default="100,1000,10000")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    print(json.dumps({"scope":"in-memory algorithm only; does not measure Relate IO","measurements":[measure(int(size),args.seed,dense) for size in args.sizes.split(",") for dense in (False,True)]},indent=2))

if __name__ == "__main__":
    main()
