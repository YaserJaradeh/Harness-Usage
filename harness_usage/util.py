"""Small parsing helpers shared by readers and pricing code."""
from datetime import datetime


def num(v):
    return int(v) if type(v) in (int, float) and 0 <= v < 10**17 else 0


def obj(v):
    return v if isinstance(v, dict) else {}


def stamp(v):
    if isinstance(v, (int, float)):
        return v / 1000 if v > 1e11 else v
    if isinstance(v, str):
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d.timestamp()
        except ValueError:
            pass
    return None
