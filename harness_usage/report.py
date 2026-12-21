"""Aggregate usage data into report dictionaries."""
from collections import Counter, defaultdict

from .pricing import (load_snapshot, normalize_what_if_pricing, pricing_from_rates,
                      provider_price, router_price)
from .tokens import Tokens
from .whatif import lookup_what_if, what_if_index


def summarize(d, rates, reference, since, until, live=None, fallback=None, what_if=None):
    names = [reference] if isinstance(reference, str) else list(reference)
    catalog = load_snapshot() if what_if is None else what_if
    index = what_if_index(catalog)
    refs = []
    for name in names:
        ids = lookup_what_if(name, index)
        if len(ids) > 1:
            raise ValueError("ambiguous what-if model: " + str(name))
        if ids:
            refs.append((ids[0], normalize_what_if_pricing(catalog[ids[0]])))
        elif name in rates:
            refs.append((name, normalize_what_if_pricing(pricing_from_rates(rates[name]))))
        else:
            raise ValueError("unknown what-if model: " + str(name))

    def inside(t):
        return (since is None and until is None) if t is None else (
            (since is None or t >= since) and (until is None or t < until))

    rows = [r for r in d.rows if inside(r[1])]
    hits = {r[0] for r in rows}
    tools = [(sid, name) for sid, t, name in d.tools if inside(t)]
    hits.update(sid for sid, _ in tools)
    sessions = {sid for sid, (lo, hi, _) in d.sessions.items()
                if inside(lo) or inside(hi) or sid in hits}
    sessions.update(hits)

    def group(rs, ss, tt):
        tokens, priced, recorded = Tokens(), 0., 0.
        what_if_totals = {name: 0.0 for name, _ in refs}
        what_if_ok = {name: True for name, _ in refs}
        priced_events = meter_events = cost_events = 0
        unpriced = Counter()
        by_price_source = defaultdict(float)
        openai_only = 0.
        openai_events = 0
        for _, _, m, provider, t, logged in rs:
            if not t.total:
                continue
            meter_events += 1
            tokens += t
            value, basis = provider_price(d.source, provider, m, t, rates, live or {}, fallback or {})
            if value is not None:
                priced += value
                priced_events += 1
                by_price_source[basis] += value
                if basis == "OpenAI Standard":
                    openai_events += 1
                    openai_only += value
            else:
                unpriced[m] += t.total
            for name, pricing in refs:
                value = router_price(t, pricing) if pricing is not None else None
                if value is None:
                    what_if_ok[name] = False
                else:
                    what_if_totals[name] += value
            if logged is not None:
                recorded += logged
                cost_events += 1
        counts = Counter(name for _, name in tt)
        what_if_json = {name: (round(what_if_totals[name], 6) if meter_events and what_if_ok[name] else None)
                        for name, _ in refs}
        return dict(sessions=len(ss), models=len({r[2] for r in rs if r[2] != "(unknown)"}),
                    events=meter_events, tokens=tokens.json() if meter_events else None,
                    api_estimate_usd=round(priced, 6) if priced_events else None,
                    api_priced_events=priced_events,
                    api_usd_by_pricing_source={k: round(v, 6) for k, v in by_price_source.items()},
                    openai_api_usd=round(openai_only, 6) if openai_events else None,
                    openai_priced_events=openai_events, unpriced_tokens=dict(unpriced),
                    reference_usd=what_if_json[refs[0][0]], what_if_usd=what_if_json,
                    opencode_logged_usd=round(recorded, 6) if cost_events else None,
                    tools=dict(counts.most_common()))

    report = group(rows, sessions, tools)
    by_model = defaultdict(list)
    for r in rows:
        by_model[(r[2], r[3])].append(r)
    report["by_model"] = [dict(model=m, provider=p, **group(rs, {r[0] for r in rs}, []))
                          for (m, p), rs in sorted(by_model.items(), key=lambda x: -sum(r[4].total for r in x[1]))]
    if d.source == "opencode":
        by_provider = defaultdict(list)
        session_providers = defaultdict(set)
        for row in rows:
            sid, _, _, provider, _, _ = row
            by_provider[provider].append(row)
            if provider:
                session_providers[sid].add(provider)
        report["by_provider"] = {}
        for provider, rs in sorted(by_provider.items(), key=lambda x: (not x[0], x[0])):
            provider_sessions = {r[0] for r in rs}
            report["by_provider"][provider or "(unknown)"] = dict(
                **group(rs, provider_sessions, []),
                model_ids=sorted({r[2] for r in rs if r[2] != "(unknown)"}))
        report["multi_provider_sessions"] = sum(len(p) > 1 for p in session_providers.values())
        report["sessions_without_provider"] = len(sessions - session_providers.keys())
    if d.source == "claude":
        groups = defaultdict(set)
        for sid in sessions:
            groups[d.sessions.get(sid, [None, None, ""])[2] or "Unattributed"].add(sid)
        report["by_profile"] = {p: group([r for r in rows if r[0] in ids], ids,
                                         [r for r in tools if r[0] in ids])
                                for p, ids in sorted(groups.items())}
    report["warnings"] = dict(d.warnings)
    return report
