"""Shared in-memory usage data and JSONL reader."""
from collections import Counter
import json


class Data:
    def __init__(self, source):
        self.source = source
        self.sessions = {}
        self.rows = []
        self.tools = []
        self.warnings = Counter()

    def mark(self, sid, ts, profile=""):
        if sid not in self.sessions:
            self.sessions[sid] = [ts, ts, profile]
        else:
            lo, hi, old_profile = self.sessions[sid]
            if ts is not None:
                self.sessions[sid][:2] = [ts if lo is None else min(ts, lo), ts if hi is None else max(ts, hi)]
            if profile and not old_profile:
                self.sessions[sid][2] = profile

    def add(self, sid, ts, model, t, provider="", logged_cost=None):
        if t.total:
            self.rows.append((sid, ts, str(model or "(unknown)"), str(provider or ""), t, logged_cost))


def jsonl(path, d):
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    if isinstance(r, dict):
                        yield r
                except ValueError:
                    d.warnings["Malformed or incomplete JSONL lines skipped"] += 1
    except OSError:
        d.warnings["Unreadable log files"] += 1
