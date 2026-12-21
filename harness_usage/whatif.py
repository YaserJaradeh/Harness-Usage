"""What-if model lookup, validation and catalog display."""
from collections import Counter, defaultdict
import difflib
from math import isfinite

from .config import PRICE_DATE
from .util import obj


def what_if_index(catalog):
    candidates = defaultdict(set)
    for mid in catalog:
        low = str(mid).lower()
        short = low.rsplit("/", 1)[-1]
        for alias in {low, short, short.replace(".", "-"), short.replace("-", ".")}:
            candidates[alias].add(mid)
    return candidates


def lookup_what_if(name, index):
    low = str(name).strip().lower()
    for alias in (low, low.replace(".", "-"), low.replace("-", ".")):
        if alias in index:
            return sorted(index[alias])
    return []


def resolve_what_if(tokens, catalog):
    index = what_if_index(catalog)
    selected = []
    for token in tokens:
        for raw in str(token).split(","):
            raw = raw.strip()
            if not raw:
                continue
            ids = lookup_what_if(raw, index)
            if not ids:
                close = difflib.get_close_matches(raw.strip().lower(), list(index), n=3)
                hint_ids = []
                for c in close:
                    hint_ids.extend(sorted(index[c]))
                hint = " (did you mean " + ", ".join(dict.fromkeys(hint_ids)) + ")" if hint_ids else ""
                raise ValueError(f"unknown what-if model '{raw}'; use --list-what-if FILTER to see available models{hint}")
            if len(ids) > 1:
                raise ValueError(f"ambiguous what-if model '{raw}'; matches " + ", ".join(ids))
            if ids[0] not in selected:
                selected.append(ids[0])
    if not selected:
        raise ValueError("no what-if models selected")
    return selected


def per_million(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x * 1e6 if isfinite(x) and x >= 0 else None


def price_text(v):
    if v is None:
        return "-"
    s = f"{v:,.6f}".rstrip("0").rstrip(".")
    if "." not in s:
        s += ".00"
    elif len(s.split(".")[1]) < 2:
        s += "0" * (2 - len(s.split(".")[1]))
    return "$" + s


def router_long_note(p):
    overrides = [x for x in (p.get("overrides") or []) if isinstance(x, dict)
                 and type(x.get("min_prompt_tokens")) in (int, float)]
    if not overrides:
        return "-"
    ov = max(overrides, key=lambda x: x["min_prompt_tokens"])
    threshold = ov["min_prompt_tokens"]

    def ratio(k):
        try:
            base = float(p.get(k))
            over = float(ov.get(k, base))
            return over / base if base else 1.0
        except (KeyError, TypeError, ValueError):
            return 1.0

    parts = []
    ip, cp, op = ratio("prompt"), ratio("input_cache_read"), ratio("completion")
    if abs(ip - 1) > 1e-9:
        parts.append(f"in x{ip:g}")
    if abs(cp - 1) > 1e-9 and abs(cp - ip) > 1e-9:
        parts.append(f"cache x{cp:g}")
    if abs(op - 1) > 1e-9:
        parts.append(f"out x{op:g}")
    return f">{threshold / 1000:g}k: " + (", ".join(parts) if parts else "override")


def print_what_if_catalog(filter_text, catalog, status):
    items = sorted(catalog.items(), key=lambda kv: str(kv[0]).lower())
    source = "live OpenRouter catalog" if status == "live" else f"bundled {PRICE_DATE} snapshot ({status})"
    filt = (filter_text or "").strip().lower()
    if not filt:
        counts = Counter(str(mid).split("/", 1)[0] if "/" in str(mid) else "custom" for mid in catalog)
        print(f"What-if pricing catalog: {len(catalog):,} models ({source}; USD per 1M tokens).")
        print("Providers: " + ", ".join(f"{p} ({n})" for p, n in sorted(counts.items())))
        print("Use --list-what-if FILTER to list matching models and rates (for example: --list-what-if claude, --list-what-if gemini, --list-what-if openai/gpt-6).")
        print("Use --list-what-if all to print every model.")
        return
    if filt not in ("all", "*"):
        items = [(mid, p) for mid, p in items if filt in str(mid).lower()]
    if not items:
        print(f"No what-if models matched '{filter_text}'. Try --list-what-if without a filter to see providers.")
        return
    print(f"What-if pricing catalog: {len(items):,} model(s) matching '{filter_text}' ({source}; USD per 1M tokens):")
    wname = max([len("Model")] + [len(str(mid)) for mid, _ in items])
    wprov = max([len("Provider")] + [len(str(mid).split("/", 1)[0] if "/" in str(mid) else "custom") for mid, _ in items])
    print(f"{'Model':<{wname}}  {'Provider':<{wprov}}  {'Input':>10}  {'Cache read':>10}  {'Output':>10}  {'Cache write':>11}  {'1h write':>9}  Long context")
    for mid, p in items:
        p = obj(p)
        provider = str(mid).split("/", 1)[0] if "/" in str(mid) else "custom"
        one_h = p.get("input_cache_write_1h")
        if one_h is None:
            for ov in p.get("overrides") or []:
                if isinstance(ov, dict) and ov.get("input_cache_write_1h") is not None:
                    one_h = ov["input_cache_write_1h"]
                    break
        print(f"{str(mid):<{wname}}  {provider:<{wprov}}  {price_text(per_million(p.get('prompt'))):>10}  {price_text(per_million(p.get('input_cache_read'))):>10}  {price_text(per_million(p.get('completion'))):>10}  {price_text(per_million(p.get('input_cache_write'))):>11}  {price_text(per_million(one_h)):>9}  {router_long_note(p)}")
    print("Missing cache-read/write prices are billed at the input rate in what-if estimates. Long-context rates apply when total input exceeds the threshold.")
