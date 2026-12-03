"""Bounded collection snapshots, declarative filters and exact query invariants."""
import re

MAX_MEMBERS=512
MAX_QUERIES=128
_ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}\Z")
_FIELD=re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

def valid_id(value):
    return type(value) is str and bool(_ID.fullmatch(value))

def collection_uri(value):
    if type(value) is not str or not value.startswith("collection://") or not 14<=len(value)<=1024 or any(ord(c)<33 or ord(c)==127 for c in value):
        raise ValueError("collection URI required")

def validate_members(members):
    if type(members) is not dict or len(members)>MAX_MEMBERS:
        raise ValueError("bounded collection member map required")
    if any(not valid_id(k) or type(v) is not dict for k,v in members.items()):
        raise ValueError("invalid collection member")

def normalized_filter(filters):
    from .guards import validate_guard
    from .events import canonical_bytes
    if type(filters) is not list or len(filters)>16:
        raise ValueError("bounded filter list required")
    for g in filters:
        validate_guard(g)
        if g["type"] not in ("equals","one_of"):
            raise ValueError("filter supports equality and membership only")
        values=[g["expected"]] if g["type"]=="equals" else g["expected"]
        if any(type(x) not in (str,int,bool) for x in values):
            raise ValueError("filter values must be scalar")
    enc=[canonical_bytes(g) for g in filters]
    if len(set(enc))!=len(enc): raise ValueError("duplicate filter")
    return sorted(filters,key=canonical_bytes)

def matches(row,filters):
    """True/False/None: missing or incompatible filter fields are indeterminate."""
    from .events import canonical_bytes
    if row is None: return False
    if type(row) is not dict: return None
    unknown=False
    for g in filters:
        v=row
        for part in g["path"][2:].split("."):
            if type(v) is not dict or part not in v:
                v=None
                break
            v=v[part]
        values=[g["expected"]] if g["type"]=="equals" else g["expected"]
        if v is None or not any(type(v) is type(x) for x in values):
            unknown=True
        elif not any(canonical_bytes(v)==canonical_bytes(x) for x in values):
            return False
    return None if unknown else True

def select_members(members,filters):
    selected={}
    for key,row in sorted(members.items()):
        matched=matches(row,filters)
        if matched is None: return None
        if matched: selected[key]=row
    return selected

def validate_query_guard(g):
    from .guards import _number
    common={"guard_version","type","aggregate","baseline","condition"}
    if type(g) is not dict or g.get("guard_version")!="1.0" or g.get("type")!="query_invariant":
        raise ValueError("invalid query invariant")
    if g.get("aggregate")=="exact_set":
        baseline=g.get("baseline")
        if set(g)!=common or g.get("condition")!="eq" or type(baseline) is not list or len(baseline)>MAX_MEMBERS or any(not valid_id(x) for x in baseline) or baseline!=sorted(set(baseline)):
            raise ValueError("invalid exact_set baseline")
    elif g.get("aggregate")=="min":
        if set(g)!=common|{"field","selected_id"} or g.get("condition")!="gte" or type(g.get("field")) is not str or not _FIELD.fullmatch(g["field"]) or not valid_id(g.get("selected_id")):
            raise ValueError("invalid min invariant")
        _number(g["baseline"])
    else:
        raise ValueError("unsupported query aggregate")

def evaluate_query_guard(g,members):
    from .guards import _number
    try:
        validate_query_guard(g)
        validate_members(members)
        if g["aggregate"]=="exact_set":
            return sorted(members)==g["baseline"]
        # The selected winner must still be present at the original price;
        # a higher minimum does not justify an action using an old price.
        if not members or g["selected_id"] not in members: return False
        prices={key:_number(row[g["field"]]) for key,row in members.items()}
        baseline=_number(g["baseline"])
        return prices[g["selected_id"]]==baseline and min(prices.values())>=baseline
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return False
