"""Load a small, explicit allowlist of local model settings, never shell code."""
import os
from pathlib import Path

KEYS=frozenset(("GEMINI_API_KEY","GOOGLE_API_KEY","OPENAI_API_KEY","RETRACT_GEMINI_MODEL"))

def load_local_env(path=".env",*,environ=None):
    """Read only the selected file; existing environment wins.

    Supports literal KEY=value, optional surrounding single/double quotes,
    blank lines and full-line comments. No expansion or shell execution.
    Unknown assignments are ignored. Errors never include secret values.
    """
    env=os.environ if environ is None else environ
    path=Path(path)
    if not path.exists():
        return
    if not path.is_file() or path.stat().st_size>65536:
        raise ValueError("invalid local .env file")
    try:
        lines=path.read_text(encoding="utf-8").splitlines()
    except (OSError,UnicodeError):
        raise ValueError("cannot read local .env file") from None
    values={}
    for n,line in enumerate(lines,1):
        line=line.strip()
        if not line or line.startswith("#"):
            continue
        name,sep,value=line.partition("=")
        if not sep:
            raise ValueError(f"invalid .env assignment at line {n}")
        name=name.strip()
        if name not in KEYS:
            continue
        if name in values:
            raise ValueError(f"duplicate .env setting at line {n}")
        value=value.strip()
        if value.startswith(("'",'"')):
            if len(value)<2 or value[-1]!=value[0]:
                raise ValueError(f"invalid .env quote at line {n}")
            value=value[1:-1]
        if any(ord(c)<32 or ord(c)==127 for c in value):
            raise ValueError(f"invalid .env value at line {n}")
        values[name]=value
    for name,value in values.items():
        env.setdefault(name,value)
