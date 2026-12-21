"""Claude Code session log reader."""
from collections import defaultdict

from ..data import jsonl
from ..tokens import Tokens, claude_tokens
from ..util import obj, stamp


def claude(roots, d, with_tools):
    # A request can be represented by several streamed content blocks or copied into a fork.
    # Store only usage metadata and the separate tool IDs, never message text.
    requests, tools_seen, orgs = {}, set(), defaultdict(set)
    for profile, root in roots:
        project = root if root.name == "projects" else root / "projects"
        for f in project.rglob("*.jsonl"):
            for r in jsonl(f, d):
                sid = r.get("sessionId")
                if not sid:
                    continue
                ts = stamp(r.get("timestamp"))
                explicit = r.get("organizationId") or r.get("organizationUuid") or r.get("ownerOrganizationUuid") or r.get("orgId")
                if explicit:
                    orgs[sid].add(str(explicit))
                d.mark(sid, ts, profile)
                if r.get("type") != "assistant":
                    continue
                m = obj(r.get("message"))
                rid = m.get("id") or r.get("requestId") or r.get("uuid")
                key = str(rid) if rid else (sid, ts, r.get("apiBlockIndex"))
                t = claude_tokens(obj(m.get("usage")))
                if t.total:
                    old = requests.get(key)
                    if old:
                        old_sid, first_ts, old_model, old_t = old
                        t = Tokens(*(max(x, y) for x, y in zip(t.vals(), old_t.vals())))
                        requests[key] = (old_sid, first_ts if first_ts is not None else ts,
                                         old_model or m.get("model"), t)
                    else:
                        requests[key] = sid, ts, m.get("model"), t
                if with_tools:
                    for part in m.get("content") or []:
                        part = obj(part)
                        if part.get("type") not in ("tool_use", "server_tool_use"):
                            continue
                        k = part.get("id") or (key, part.get("name"))
                        if k not in tools_seen:
                            tools_seen.add(k)
                            d.tools.append((sid, ts, part.get("name") or "(unknown)"))
    for sid, ids in orgs.items():
        if not d.sessions[sid][2]:
            d.sessions[sid][2] = "Org " + next(iter(ids))[:8] if len(ids) == 1 else "Mixed (shared session)"
    for sid, ts, model, t in requests.values():
        d.add(sid, ts, model, t, "anthropic")
    if not d.sessions:
        d.warnings["No Claude Code sessions found"] += 1
    elif any(not s[2] for s in d.sessions.values()):
        d.warnings["Claude sessions without historical organization metadata are Unattributed; use --claude-profile LABEL=DIR for separate stores"] += 1
