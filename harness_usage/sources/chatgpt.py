"""ChatGPT export reader."""
import json
import re
import zipfile

from ..tokens import Tokens, codex_tokens
from ..util import obj, stamp


def chatgpt(path, d):
    if path is None:
        d.warnings["ChatGPT is separate from Codex. Supply a local ChatGPT data export with --chatgpt-export; exports may not contain billable token counts."] += 1
        return

    def ingest(conversations, seen):
        if not isinstance(conversations, list):
            raise ValueError("expected a list of exported conversations")
        for c in conversations:
            c = obj(c)
            sid = c.get("conversation_id") or c.get("id")
            if not sid or sid in seen:
                continue
            seen.add(sid)
            d.mark(sid, stamp(c.get("create_time"))); d.mark(sid, stamp(c.get("update_time")))
            for n in obj(c.get("mapping")).values():
                m = obj(obj(n).get("message"))
                if obj(m.get("author")).get("role") != "assistant":
                    continue
                md = obj(m.get("metadata")); model = md.get("model_slug") or md.get("model")
                ts = stamp(m.get("create_time"))
                d.mark(sid, ts)
                u = obj(md.get("usage") or m.get("usage"))
                t = codex_tokens(dict(u, cached_input_tokens=obj(u.get("input_tokens_details")).get("cached_tokens", u.get("cached_input_tokens")),
                                      reasoning_output_tokens=obj(u.get("output_tokens_details")).get("reasoning_tokens", u.get("reasoning_output_tokens"))))
                if t.total:
                    d.add(sid, ts, model, t, "openai")
                elif model:
                    d.rows.append((sid, ts, str(model), "openai", Tokens(), None))

    seen = set()
    try:
        if path.is_dir():
            files = sorted(f for f in path.rglob("*.json") if re.fullmatch(r"conversations(?:[-_]\d+)?\.json", f.name))
            if not files:
                raise ValueError("no conversations JSON found in export directory")
            for f in files:
                with f.open(encoding="utf-8-sig") as file:
                    ingest(json.load(file), seen)
        elif zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                files = [n for n in z.namelist() if re.fullmatch(r"conversations(?:[-_]\d+)?\.json", n.rsplit("/", 1)[-1])]
                if not files:
                    raise ValueError("no conversations JSON found inside ZIP")
                for f in sorted(files):
                    with z.open(f) as file:
                        ingest(json.load(file), seen)
        else:
            with path.open(encoding="utf-8-sig") as f:
                ingest(json.load(f), seen)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        d.warnings["ChatGPT export could not be fully read: " + str(exc)] += 1
    if d.sessions and not any(r[4].total for r in d.rows):
        d.warnings["This ChatGPT export reports no explicit input/output counters; tokens and cost are unavailable, not zero"] += 1
