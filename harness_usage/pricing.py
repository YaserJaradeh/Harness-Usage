"""Provider pricing and OpenRouter catalog handling."""
import json
from math import isfinite
from pathlib import Path
import re
from urllib.request import Request, urlopen

from .config import ANTHROPIC_RATES, ROUTER_URL
from .util import obj


def canonical(model):
    m = model.removeprefix("openai/")
    return re.sub(r"-20\d\d-\d\d-\d\d$", "", m)


def dollars(t, model, rates):
    rate = rates.get(model)
    if rate is None:
        return None
    i, r, o, w, threshold = rate
    if t.write and w is None:
        return None
    long = bool(threshold and t.input > threshold)
    return ((t.fresh * i + t.read * r + t.write * (w or 0)) * (2 if long else 1)
            + t.output * o * (1.5 if long else 1)) / 1e6


def load_snapshot():
    snapshot = Path(__file__).with_name("openrouter_rates.json")
    try:
        return obj(json.loads(snapshot.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def fetch_router(disabled):
    """Return (live_by_id_and_slug, primary_by_id, fallback_snapshot, status)."""
    # A single catalog GET with no credentials, model IDs or user/session data.
    fallback = load_snapshot()
    if disabled:
        return {}, {}, fallback, "offline"
    try:
        req = Request(ROUTER_URL, headers={"Accept": "application/json", "User-Agent": "harness-usage/2"})
        with urlopen(req, timeout=4) as response:
            payload = response.read(12_000_001)
        if len(payload) > 12_000_000:
            raise ValueError("catalog too large")
        models = obj(json.loads(payload)).get("data")
        if not isinstance(models, list):
            raise ValueError("missing catalog")
        live, primary = {}, {}
        for m in models:
            m = obj(m)
            rates = obj(m.get("pricing"))
            if not rates:
                continue
            model = m.get("id")
            if isinstance(model, str):
                live[model] = rates
                primary[model] = rates
            slug = m.get("canonical_slug")
            if isinstance(slug, str):
                live[slug] = rates
        if not primary:
            raise ValueError("empty catalog")
        return live, primary, fallback, "live"
    except (OSError, ValueError):
        return {}, {}, fallback, "unavailable"


def router_catalog(disabled):
    live, primary, fallback, status = fetch_router(disabled)
    return live, fallback, status


def router_price(t, p):
    if not p:
        return None
    rates = dict(p)
    overrides = p.get("overrides")
    if isinstance(overrides, list):
        applicable = [x for x in overrides if isinstance(x, dict)
                      and type(x.get("min_prompt_tokens")) in (int, float)
                      and t.input > x["min_prompt_tokens"]]
        if applicable:
            rates.update(max(applicable, key=lambda x: x["min_prompt_tokens"]))
    q = min(t.reasoning, t.output)
    hour = min(t.write, t.cache_write_hour) if rates.get("input_cache_write_1h") is not None else 0
    active = [(t.fresh, "prompt"), (t.read, "input_cache_read"), (t.write - hour, "input_cache_write"),
              (hour, "input_cache_write_1h"),
              (t.output - q, "completion"),
              (q, "internal_reasoning" if rates.get("internal_reasoning") is not None else "completion")]
    total = 0.
    for count, k in active:
        if not count:
            continue
        try:
            rate = float(rates[k])
        except (KeyError, ValueError, TypeError):
            return None
        if not isfinite(rate) or rate < 0:
            return None
        total += count * rate
    return total


def normalize_what_if_pricing(p):
    """Fill missing cache prices with the input rate so any catalog model can price a token mix."""
    if not isinstance(p, dict) or p.get("prompt") is None or p.get("completion") is None:
        return None
    q = dict(p)
    prompt = q.get("prompt")
    if q.get("input_cache_read") is None:
        q["input_cache_read"] = prompt
    if q.get("input_cache_write") is None:
        q["input_cache_write"] = prompt
    overrides = q.get("overrides")
    if isinstance(overrides, list):
        fixed = []
        for x in overrides:
            if not isinstance(x, dict):
                continue
            x = dict(x)
            xp = x.get("prompt", prompt)
            if x.get("input_cache_read") is None:
                x["input_cache_read"] = xp
            if x.get("input_cache_write") is None:
                x["input_cache_write"] = xp
            fixed.append(x)
        q["overrides"] = fixed
    return q


def pricing_from_rates(vals):
    """Convert a legacy --rates [input, cache read, output, cache write, long threshold] tuple to catalog form."""
    i, r, o, w, threshold = vals
    w = i if w is None else w
    p = dict(prompt=i / 1e6, completion=o / 1e6, input_cache_read=r / 1e6, input_cache_write=w / 1e6)
    if threshold:
        p["overrides"] = [dict(min_prompt_tokens=threshold, prompt=2 * i / 1e6, completion=1.5 * o / 1e6,
                               input_cache_read=2 * r / 1e6, input_cache_write=2 * w / 1e6)]
    return p


def provider_price(source, provider, model, t, rates, live, fallback):
    provider = provider.lower()
    if provider == "openrouter":
        direct = router_price(t, live.get(model))
        if direct is not None:
            return direct, "OpenRouter live"
        value = router_price(t, fallback.get(model))
        return value, "OpenRouter snapshot"
    p = canonical(model)
    if provider in ("anthropic", "claude-agent"):
        rate = ANTHROPIC_RATES.get(p)
        if rate:
            i, r, o, w, w1 = rate
            hour = min(t.write, t.cache_write_hour)
            result = (t.fresh * i + t.read * r + t.output * o + (t.write - hour) * w + hour * w1) / 1e6
            return result * (5 if p == "claude-haiku-5-5" and t.input > 100000 else 1), "Anthropic Standard"
    if provider in ("openai", "openai-codex", "chatgpt") or (source == "codex" and not provider):
        return dollars(t, p, rates), "OpenAI Standard"
    return None, ""
