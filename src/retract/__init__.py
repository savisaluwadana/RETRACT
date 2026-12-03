"""RETRACT: causal recovery infrastructure; lazy public exports for CLI use."""
from importlib import import_module

__version__ = "0.1.0"
_EXPORTS={
    "RetractClient":"sdk","decision_ref":"sdk","ProposedRecovery":"sdk","Preview":"sdk",
    "Status":"domain","Evidence":"domain","Decision":"domain","Option":"recovery","RevisionConflict":"store"
}
__all__=list(_EXPORTS)

def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value=getattr(import_module("."+_EXPORTS[name],__name__),name)
    globals()[name]=value
    return value
