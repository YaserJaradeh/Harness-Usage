"""Read-only local usage reporting for Codex, Claude Code and OpenCode."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path

from .config import (CLAUDE_URL, HOME, LAST_DAYS, PRICE_DATE, PRICE_URL, RATES,
                     ROUTER_URL, SOURCES, relative_window)
from .data import Data
from .pricing import fetch_router, pricing_from_rates
from .report import summarize
from .sources import chatgpt, claude, codex, opencode
from .util import stamp
from .whatif import (lookup_what_if, print_what_if_catalog, resolve_what_if,
                     what_if_index)


def cash(v):
    return "-" if v is None else f"\u0024{v:,.4f}"


def run(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    a.add_argument("source", nargs="?", choices=("all", *SOURCES, "chatgpt"), default="all")
    a.add_argument("--last", choices=LAST_DAYS, help="rolling 1, 7, or 30 days ending now or at --until; alternative to --since")
    a.add_argument("--offline", action="store_true", help="skip live OpenRouter pricing; use bundled rate snapshot")
    a.add_argument("--since", help="inclusive ISO date/time (local if no offset)")
    a.add_argument("--until", help="exclusive ISO date/time (local if no offset)")
    a.add_argument("--detail", action="store_true", help="show model breakdown for all sources")
    a.add_argument("--tools", action="store_true", help="count recorded tool calls")
    a.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    a.add_argument("--what-if", "--reference-model", dest="reference_model", action="append", metavar="MODEL",
                   help="what-if pricing model(s): OpenRouter model ID or short name, comma-separated or repeated; default openai/gpt-6.2-sol")
    a.add_argument("--list-what-if", nargs="?", const="", metavar="FILTER",
                   help="list OpenRouter what-if models and rates matching FILTER and exit; no FILTER shows providers, 'all' shows every model")
    a.add_argument("--rates", type=Path, help="JSON overrides: model -> [input, cache read, output, cache write or null, long threshold or 0]; also adds or overrides what-if models")
    a.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME") or HOME / ".codex"))
    a.add_argument("--claude-home", type=Path, default=Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude"))
    a.add_argument("--claude-profile", action="append", default=[], metavar="LABEL=DIR", help="named Claude config root; repeat for both organizations")
    ocdir = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share") / "opencode"
    opts = [ocdir / "opencode.db",
            Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData/Local") / "opencode/opencode.db",
            HOME / "Library/Application Support/opencode/opencode.db"]
    a.add_argument("--opencode-db", type=Path, default=Path(os.environ.get("OPENCODE_DB") or next((p for p in opts if p.is_file()), opts[0])))
    a.add_argument("--chatgpt-export", type=Path, help="local export ZIP, directory or conversations JSON")
    args = a.parse_args(argv)
    since, until = stamp(args.since), stamp(args.until)
    if (args.since and since is None) or (args.until and until is None) or (
        since is not None and until is not None and since >= until):
        a.error("supply valid ISO dates with --until after --since")
    try:
        since, until = relative_window(args.last, since, until)
    except ValueError as exc:
        a.error(str(exc))
    rates = dict(RATES)
    overrides = {}
    if args.rates:
        try:
            extras = json.loads(args.rates.read_text(encoding="utf-8-sig"))
            if not isinstance(extras, dict):
                raise ValueError("rates file must be a JSON object")
            for k, v in extras.items():
                if not isinstance(v, list) or len(v) != 5 or any(
                    not (j == 3 and x is None) and not (type(x) in (int, float) and 0 <= x < 1e10)
                    for j, x in enumerate(v)):
                    raise ValueError("invalid rate for " + k)
                rates[k] = v
                overrides[k] = v
        except (ValueError, OSError, AttributeError) as e:
            a.error(str(e))
    live, primary, fallback, router_status = fetch_router(args.offline)
    what_if_catalog = dict(primary if primary else fallback)
    if overrides:
        index = what_if_index(what_if_catalog)
        for k, v in overrides.items():
            ids = lookup_what_if(k, index)
            key = ids[0] if len(ids) == 1 else k
            what_if_catalog[key] = pricing_from_rates(v)
    if args.list_what_if is not None:
        print_what_if_catalog(args.list_what_if, what_if_catalog, router_status)
        return 0
    try:
        references = resolve_what_if(args.reference_model or ["openai/gpt-6.2-sol"], what_if_catalog)
    except ValueError as exc:
        a.error(str(exc))
    profiles = []
    for item in args.claude_profile:
        label, sep, directory = item.partition("=")
        if not sep or not label.strip() or not directory.strip():
            a.error("--claude-profile must be LABEL=DIR")
        p = Path(directory).expanduser().resolve()
        if any(p == q for _, q in profiles):
            a.error("Claude profile paths must be distinct; shared logs cannot be split by login")
        profiles.append((label, p))
    if args.claude_home.resolve() not in {p for _, p in profiles}:
        profiles.append(("", args.claude_home))
    all_sources = [*SOURCES, *(["chatgpt"] if args.chatgpt_export else [])]
    sources = all_sources if args.source == "all" else [args.source]
    reports, datasets = {}, {}
    for source in sources:
        d = Data(source)
        if source == "codex":
            codex(args.codex_home, d, args.tools)
        elif source == "claude":
            claude(profiles, d, args.tools)
        elif source == "opencode":
            opencode(args.opencode_db, d, args.tools)
        else:
            chatgpt(args.chatgpt_export, d)
        datasets[source] = d
    for source, d in datasets.items():
        reports[source] = summarize(d, rates, references, since, until, live, fallback, what_if_catalog)
    if args.json:
        print(json.dumps(dict(pricing_snapshot=PRICE_DATE, pricing_source=PRICE_URL,
                              reference_model=references[0], reference_models=references,
                              what_if_pricing_date=PRICE_DATE, reports=reports,
                              pricing_sources=dict(openai=PRICE_URL, anthropic=CLAUDE_URL, openrouter=ROUTER_URL),
                              openrouter_catalog=router_status,
                              window=dict(since_epoch=since, until_epoch=until)), indent=2))
    else:
        def fmt(t, k):
            return f"{t[k]:,}" if t else "-"

        def line(label, x):
            t = x["tokens"]
            base = f"{label:<12} {x['sessions']:>8,} {x['models']:>7,} {fmt(t, 'input'):>16} {fmt(t, 'output'):>14} {fmt(t, 'cache_read'):>14} {cash(x['api_estimate_usd']):>13}"
            if len(references) == 1:
                base += f" {cash(x['reference_usd']):>13}"
            print(base)

        header = f"{'Source':<12} {'Sessions':>8} {'Models':>7} {'Input':>16} {'Output':>14} {'Cached in':>14} {'API estimate':>13}"
        if len(references) == 1:
            header += f" {'What-if':>13}"
        print(header)
        for source, x in reports.items():
            line(source, x)
        if len(references) == 1:
            what_if_note = f"what-if rates all measured usage as {references[0]}."
        else:
            what_if_note = f"what-if reprices all measured usage at each selected model ({len(references)} models; see table below)."
        print(f"\nUSD, not billed charges. OpenAI Standard rates ({PRICE_DATE}); {what_if_note}")
        print("Input includes cache reads/writes. Output includes recorded reasoning. '-' means unavailable.")
        print("API estimate uses the recorded provider and model where priced; what-if includes all measured usage.")
        if router_status == "live":
            print("OpenRouter catalog: live.")
        elif router_status == "offline":
            print(f"OpenRouter catalog: offline; using bundled {PRICE_DATE} snapshot.")
        else:
            print(f"OpenRouter catalog: unavailable; using bundled {PRICE_DATE} snapshot.")
        if args.last:
            print(f"Window: last {LAST_DAYS[args.last] * 24} hours, ending {datetime.fromtimestamp(until).isoformat(sep=' ', timespec='seconds')}.")
        if len(references) > 1:
            print(f"\nWhat-if estimates (measured tokens repriced at each model; OpenRouter rates, {PRICE_DATE} snapshot date):")
            wname = max([len("Model")] + [len(n) for n in references])
            srcw = 12
            print(f"{'Model':<{wname}}  " + "  ".join(f"{s:>{srcw}}" for s in reports) + f"  {'Total':>{srcw}}")
            for n in references:
                vals = [reports[s].get("what_if_usd", {}).get(n) for s in reports]
                tot = sum(v for v in vals if v is not None) if any(v is not None for v in vals) else None
                print(f"{n:<{wname}}  " + "  ".join(f"{cash(v):>{srcw}}" for v in vals) + f"  {cash(tot):>{srcw}}")
        for source, x in reports.items():
            if source == "opencode" and (x["by_provider"] or x["sessions_without_provider"]):
                print("\nOpenCode by recorded provider:")
                print(f"{'Provider':<22} {'Sessions':>8} {'Models':>7} {'Input':>16} {'Output':>14} {'Cached in':>14} {'API estimate':>13} {'Logged cost':>13}")
                for provider, b in x["by_provider"].items():
                    t = b["tokens"]
                    print(f"{provider:<22} {b['sessions']:>8,} {b['models']:>7,} {fmt(t, 'input'):>16} {fmt(t, 'output'):>14} {fmt(t, 'cache_read'):>14} {cash(b['api_estimate_usd']):>13} {cash(b['opencode_logged_usd']):>13}")
                    if b["unpriced_tokens"] and b["api_priced_events"]:
                        print(f"  {sum(b['unpriced_tokens'].values()):,} tokens not included in this API estimate.")
                print(f"  {x['multi_provider_sessions']:,} sessions used multiple providers (counted once per provider, once overall).")
                if x["sessions_without_provider"]:
                    print(f"  {x['sessions_without_provider']:,} sessions had no identifiable provider in the selected window.")
            if args.detail or args.source != "all":
                if x["by_model"]:
                    if len(references) == 1:
                        print(f"\n{source} models (sessions | input | output | cache read | cache write | reasoning | API estimate | what-if):")
                    else:
                        print(f"\n{source} models (sessions | input | output | cache read | cache write | reasoning | API estimate | what-if: " + " | ".join(references) + "):")
                for m in x["by_model"]:
                    t = m["tokens"]
                    base = (f"  {m['model']}" + (f" [{m['provider']}]" if m['provider'] else "") +
                            f": {m['sessions']:,} | " + " | ".join(fmt(t, k) for k in ("input", "output", "cache_read", "cache_write", "reasoning")) +
                            f" | {cash(m['api_estimate_usd'])}")
                    if len(references) == 1:
                        base += f" | {cash(m['reference_usd'])}"
                    else:
                        base += " | " + " | ".join(cash(m["what_if_usd"].get(n)) for n in references)
                    print(base)
            for p, b in x.get("by_profile", {}).items():
                t = b["tokens"]
                if len(references) == 1:
                    print(f"  Claude {p}: {b['sessions']:,} sessions, {fmt(t, 'input')} input, {fmt(t, 'output')} output, {cash(b['reference_usd'])} what-if")
                else:
                    detail = ", ".join(f"{n} {cash(b['what_if_usd'].get(n))}" for n in references)
                    print(f"  Claude {p}: {b['sessions']:,} sessions, {fmt(t, 'input')} input, {fmt(t, 'output')} output, what-if: {detail}")
            if x["api_usd_by_pricing_source"]:
                print(f"  {source} pricing: " + ", ".join(f"{basis} {cash(v)}" for basis, v in x["api_usd_by_pricing_source"].items()))
            if x["unpriced_tokens"]:
                print(f"  {source}: {sum(x['unpriced_tokens'].values()):,} tokens have no matched provider rate.")
            if source == "opencode" and x["opencode_logged_usd"] is not None:
                print(f"  OpenCode's own recorded estimate: {cash(x['opencode_logged_usd'])} (not billed charges).")
            if args.tools and x["tools"]:
                print(f"  {source} tool calls: {sum(x['tools'].values()):,} (" +
                      ", ".join(f"{n}: {c:,}" for n, c in list(x["tools"].items())[:12]) + ")")
            for w, n in x["warnings"].items():
                print(f"  {source}: {w}" + (f" ({n:,})" if n > 1 else ""))
    return 0


def main(argv=None):
    return run(argv)
