"""Measure full native SDK operations with journaling enabled.

No benchmark-only mutation path. Each sample uses a new database, checks
independent status agreement and reports raw timings rather than extrapolation.
"""
import argparse
import json
import os
import platform
import statistics
from importlib.metadata import version
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from .sdk import RetractClient,decision_ref
from .domain import Status
from .causal import reference_statuses

def timed(fn):
    start=perf_counter_ns()
    value=fn()
    return value,perf_counter_ns()-start

def summarize(samples):
    values=sorted(samples)
    if not values:
        raise ValueError("empty sample")
    return {"count":len(values),"p50_ns":statistics.median(values),"p95_ns":values[ceil(.95*len(values))-1],"min_ns":values[0],"max_ns":values[-1],"raw_ns":list(samples)}

def measure(size,seed=42,dense=False,replay=False):
    if type(size) is not int or not 10<=size<=10000:
        raise ValueError("native size must be 10..10000")
    import random
    root=random.Random(seed).randrange(10)
    with TemporaryDirectory() as temp:
        path=Path(temp)/"bench.rl"
        client,open_ns=timed(lambda:RetractClient(path))
        with client as c:
            facts=[]
            observe_ns=[]
            register_ns=[]
            for i in range(10):
                fact,ns=timed(lambda i=i:c.observe(f"root-{i}",True))
                facts.append(fact)
                observe_ns.append(ns)
            for i in range(size):
                dep=facts[i%10] if i<10 or i//10%8==0 else decision_ref(f"d{i-10}")
                _,ns=timed(lambda i=i,dep=dep:c.decide(f"d{i}",[[dep]]))
                register_ns.append(ns)
            snapshot,before_read_ns=timed(c._store.snapshot)
            before=snapshot.statuses()
            old_ids=[facts[i].id for i in (range(10) if dense else [root])]
            correction_ns=[]
            for i in (range(10) if dense else [root]):
                _,ns=timed(lambda i=i:c.observe(f"root-{i}",False,status=Status.INVALID))
                correction_ns.append(ns)
            after,after_read_ns=timed(c._store.snapshot)
            (incremental,affected),inc_ns=timed(lambda:after.incremental(before,old_ids))
            full,full_ns=timed(after.statuses)
            reference,oracle_ns=timed(lambda:reference_statuses(after))
            if not incremental==full==reference:
                raise AssertionError("native snapshot disagrees with reference")
            expected=size if dense else sum(i%10==root for i in range(size))
            if len(affected)!=expected or sum(v==Status.INVALID for v in full.values())!=expected:
                raise AssertionError("unexpected affected closure")
            journal,journal_ns=timed(c.history)
            replay_ns=None
            if replay:
                verified,replay_ns=timed(c.verify_history)
                if verified["head"]!=journal[-1]["hash"]:
                    raise AssertionError("replay head mismatch")
            revision=c.revision
            head=journal[-1]["hash"]
        db_bytes=sum(p.stat().st_size for p in Path(temp).iterdir() if p.is_file())
        with RetractClient(path) as c:
            if c.history()[-1]["hash"]!=head or c.statuses()!=full:
                raise AssertionError("reopen mismatch")
        return {"size":size,"seed":seed,"workload":"dense" if dense else "sparse","revision":revision,"database_files_bytes_after_close":db_bytes,"affected":len(affected),"evaluations_full":size,"evaluations_incremental":len(affected),"reduction":1-len(affected)/size,"correct":True,"reopened":True,"open_ns":open_ns,"seed_observation_ns":summarize(observe_ns),"registration_ns":summarize(register_ns),"correction_ns":summarize(correction_ns),"correction_total_ns":sum(correction_ns),"snapshot_before_ns":before_read_ns,"snapshot_after_ns":after_read_ns,"incremental_algorithm_ns":inc_ns,"full_algorithm_ns":full_ns,"oracle_ns":oracle_ns,"journal_check_ns":journal_ns,"replay_ns":replay_ns}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes",default="20,100")
    parser.add_argument("--repeats",type=int,default=3)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--replay",action="store_true",help="also measure full replay; potentially expensive")
    args=parser.parse_args()
    if not 1<=args.repeats<=10:
        parser.error("repeats must be 1..10")
    sizes=[int(s) for s in args.sizes.split(",")]
    result={"scope":"native Relate public SDK; full journal validation and hashing enabled; algorithm-only evaluation separately timed","environment":{"python":platform.python_version(),"platform":platform.platform(),"machine":platform.machine(),"processor":platform.processor(),"logical_cpus":os.cpu_count(),"relate_db":version("relate-db")},"samples":[]}
    for size in sizes:
        for dense in (False,True):
            for repeat in range(args.repeats):
                result["samples"].append(measure(size,args.seed+repeat,dense,args.replay))
    result["aggregates"]=[]
    for size in sizes:
        for workload in ("sparse","dense"):
            group=[m for m in result["samples"] if m["size"]==size and m["workload"]==workload]
            result["aggregates"].append({"size":size,"workload":workload,"correction_total_ns":summarize([m["correction_total_ns"] for m in group]),"snapshot_after_ns":summarize([m["snapshot_after_ns"] for m in group]),"incremental_algorithm_ns":summarize([m["incremental_algorithm_ns"] for m in group]),"full_algorithm_ns":summarize([m["full_algorithm_ns"] for m in group])})
    print(json.dumps(result,indent=2,sort_keys=True))

if __name__=="__main__":
    main()
