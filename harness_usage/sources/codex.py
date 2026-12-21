"""Codex session log reader."""
from ..data import jsonl
from ..tokens import Tokens, codex_tokens, diff
from ..util import obj, stamp


def codex(root, d, with_tools):
    files = [f for k in ("sessions", "archived_sessions")
             for f in (root / k).rglob("*.jsonl")]
    if not files:
        d.warnings["No Codex session logs found"] += 1
    files.sort(key=lambda f: f.stat().st_size, reverse=True)
    for f in files:
        sid, model = f.stem, None
        provider, prev, covered = "", Tokens(), Tokens()
        turns, seen, tool_ids = {}, set(), set()
        for r in jsonl(f, d):
            p, ty, ts = obj(r.get("payload")), r.get("type"), stamp(r.get("timestamp"))
            if ty == "session_meta":
                sid = p.get("id") or p.get("session_id") or sid
                if sid in d.sessions:
                    break
                provider = p.get("model_provider") or ""
            d.mark(sid, ts)
            if ty == "turn_context":
                model = p.get("model") or model
                turns[p.get("turn_id")] = model
            elif ty == "token_usage_record":
                rid = p.get("response_id")
                if rid and rid in seen:
                    continue
                if rid:
                    seen.add(rid)
                t = codex_tokens(obj(p.get("usage")))
                covered = covered + t
                d.add(sid, ts, p.get("model") or turns.get(p.get("turn_id")) or model, t, provider)
            elif ty == "event_msg" and p.get("type") == "token_count":
                info = obj(p.get("info"))
                if not isinstance(info.get("total_token_usage"), dict):
                    continue
                cur = codex_tokens(info["total_token_usage"], info.get("last_usage_includes_reasoning", True))
                if cur == prev:
                    continue
                delta = diff(cur, prev) if cur.total >= prev.total else cur
                missing = diff(delta, covered)
                if missing.total:
                    d.add(sid, ts, model, missing, provider)
                    d.warnings["Codex legacy usage deltas used; request-level pricing can be approximate"] += 1
                covered, prev = diff(covered, delta), cur
            elif with_tools and ty == "response_item" and p.get("type") in ("function_call", "custom_tool_call", "web_search_call"):
                key = p.get("call_id") or p.get("id") or r.get("ordinal")
                if key is None or key not in tool_ids:
                    tool_ids.add(key)
                    d.tools.append((sid, ts, p.get("name") or p["type"]))
