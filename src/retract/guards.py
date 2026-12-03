"""Pure, bounded, serializable guard semantics (version 1.0)."""
import re
from decimal import Decimal
from fractions import Fraction

_PATH=re.compile(r"\$(?:\.[A-Za-z_][A-Za-z0-9_]*){1,16}\Z")
_DECIMAL=re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")

def _number(value):
    if type(value) is not str or len(value)>64 or not _DECIMAL.fullmatch(value):
        raise ValueError("decimal string required")
    return Fraction(Decimal(value))

def validate_guard(g):
    if type(g) is dict and g.get("type")=="query_invariant":
        from .collections import validate_query_guard
        return validate_query_guard(g)
    if type(g) is not dict or g.get("guard_version")!="1.0" or type(g.get("path")) is not str or not _PATH.fullmatch(g["path"]):
        raise ValueError("invalid guard version or path")
    kind=g.get("type")
    common={"guard_version","type","path"}
    if kind=="equals":
        if set(g)!=common|{"expected"} or g["expected"] is None:
            raise ValueError("invalid equals guard")
    elif kind=="one_of":
        if set(g)!=common|{"expected"} or type(g["expected"]) is not list or not 1<=len(g["expected"])<=64 or any(x is None for x in g["expected"]):
            raise ValueError("invalid one_of guard")
    elif kind=="relative_tolerance":
        if set(g)!=common|{"baseline","tolerance"}:
            raise ValueError("invalid tolerance guard")
        baseline,tolerance=_number(g["baseline"]),_number(g["tolerance"])
        if baseline==0 or tolerance<0:
            raise ValueError("zero baseline or negative tolerance")
    else:
        raise ValueError("unsupported guard type")

def evaluate_guard(g,content):
    """False on invalid guard, missing/null projection, or incompatible value."""
    from .events import canonical_bytes
    try:
        validate_guard(g)
        if g["type"]=="query_invariant":
            from .collections import evaluate_query_guard
            return evaluate_query_guard(g,content)
        value=content
        for key in g["path"][2:].split("."):
            if type(value) is not dict or key not in value:
                return False
            value=value[key]
        if value is None: return False
        kind=g["type"]
        if kind=="equals":
            return canonical_bytes(value)==canonical_bytes(g["expected"])
        if kind=="one_of":
            return any(canonical_bytes(value)==canonical_bytes(x) for x in g["expected"])
        v,b,t=_number(value),_number(g["baseline"]),_number(g["tolerance"])
        return abs(v-b)<=abs(b)*t
    except (ValueError,TypeError,ArithmeticError,RecursionError):
        return False
