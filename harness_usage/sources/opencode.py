"""OpenCode SQLite reader."""
from contextlib import closing
import json
import sqlite3

from ..tokens import open_tokens
from ..util import obj, stamp


def read_oc_row(d, sid, ts, raw):
    try:
        m = obj(json.loads(raw))
    except (ValueError, TypeError):
        d.warnings["Malformed OpenCode messages skipped"] += 1
        return
    model = obj(m.get("model"))
    t = open_tokens(obj(m.get("tokens")))
    cost = m.get("cost")
    d.mark(sid, ts)
    model_id = model.get("id") or m.get("modelID")
    provider = str(model.get("providerID") or m.get("providerID") or "").strip().lower()
    if t.total:
        d.add(sid, ts, model_id, t, provider,
              cost if type(cost) in (int, float) and 0 <= cost < 10**12 else None)
    elif provider:
        # Count provider participation even when the assistant record has no token counters.
        d.rows.append((sid, ts, str(model_id or "(unknown)"), provider, t, None))


def opencode(dbpath, d, with_tools):
    if not dbpath.is_file():
        d.warnings["No OpenCode SQLite database found; set --opencode-db for a custom path"] += 1
        return
    try:
        with closing(sqlite3.connect(dbpath.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "session_v2" in tables:
                for sid, start, end in db.execute("SELECT id,time_created,time_updated FROM session_v2"):
                    d.mark(sid, stamp(start)); d.mark(sid, stamp(end))
                for sid, ts, raw in db.execute("SELECT session_id,time_created,data FROM session_message WHERE type='assistant'"):
                    read_oc_row(d, sid, stamp(ts), raw)
                if with_tools and "session_part" in tables:
                    for sid, ts, name in db.execute("SELECT session_id,time_created,CASE WHEN json_valid(data) THEN coalesce(json_extract(data,'$.name'),json_extract(data,'$.tool')) END FROM session_part WHERE type='tool'"):
                        d.tools.append((sid, stamp(ts), name or "(unknown)"))
            elif {"session", "message"} <= tables:
                for sid, start, end in db.execute("SELECT id,time_created,time_updated FROM session"):
                    d.mark(sid, stamp(start)); d.mark(sid, stamp(end))
                for sid, ts, raw in db.execute("SELECT session_id,time_created,data FROM message WHERE json_valid(data) AND json_extract(data,'$.role')='assistant'"):
                    read_oc_row(d, sid, stamp(ts), raw)
                if with_tools and "part" in tables:
                    for sid, ts, name in db.execute("SELECT session_id,time_created,json_extract(data,'$.tool') FROM part WHERE json_valid(data) AND json_extract(data,'$.type')='tool'"):
                        d.tools.append((sid, stamp(ts), name or "(unknown)"))
            else:
                d.warnings["Unrecognized OpenCode SQLite schema"] += 1
    except (sqlite3.Error, OSError) as exc:
        d.warnings["OpenCode read failed: " + str(exc)] += 1
