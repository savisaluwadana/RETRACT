"""Explicit scalar-leaf projections. No raw values outside the selected paths."""
import re

_PATH=re.compile(r"\$(?:\.[A-Za-z_][A-Za-z0-9_]*){1,16}\Z")

def normalize_paths(paths):
    if type(paths) not in (list,tuple) or not 1<=len(paths)<=64 or any(type(p) is not str or not _PATH.fullmatch(p) for p in paths):
        raise ValueError("bounded projection paths required")
    ordered=sorted(set(paths))
    if len(ordered)!=len(paths) or any(b.startswith(a+".") for i,a in enumerate(ordered) for b in ordered[i+1:]):
        raise ValueError("duplicate or overlapping projection paths")
    return ordered

def project(value,paths):
    """Missing paths are omitted, never replaced with trusted defaults."""
    result={}
    for path in normalize_paths(paths):
        keys=path[2:].split("."); v=value
        for key in keys:
            if type(v) is not dict or key not in v:
                break
            v=v[key]
        else:
            if type(v) not in (str,int,bool,type(None)):
                continue
            target=result
            for key in keys[:-1]: target=target.setdefault(key,{})
            target[keys[-1]]=v
    return result

def projected_hash(value,paths):
    from .events import hash_json
    return hash_json({"capture_mode":"projected","projection_paths":normalize_paths(paths),"projected_value":value})
