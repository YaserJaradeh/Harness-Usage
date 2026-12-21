# harness-usage

Token and cost reports for Codex, Claude Code, and OpenCode. Reads local logs only. Uses [uv](https://docs.astral.sh/uv/) for Python and dependencies (Python 3.10+).

## Run

Windows:

    cd C:\Work\harness-usage
    .\harness-usage.cmd --last week

macOS / Linux:

    cd /path/to/harness-usage
    chmod +x harness-usage.sh
    ./harness-usage.sh --last week

Both launchers call `uv run --project . harness-usage`. From the project folder, `uv run harness-usage --last week` works directly. Dependencies are in `pyproject.toml`; `uv sync` installs them and `uv add <package>` adds one.

## Commands

Replace `harness-usage` below with `.\harness-usage.cmd`, `./harness-usage.sh`, or `uv run harness-usage`.

    harness-usage                              # all three tools, all time
    harness-usage --last day                   # or week, month
    harness-usage codex                        # one tool
    harness-usage claude --tools               # count tool calls
    harness-usage opencode --detail            # model breakdown
    harness-usage --since 2026-12-01 --json
    harness-usage --offline                    # use bundled price snapshot

## What-if pricing

Default what-if model is `openai/gpt-6.2-sol`. Prices come from OpenRouter's API; `harness_usage/openrouter_rates.json` is the offline fallback.

    harness-usage --list-what-if               # providers
    harness-usage --list-what-if claude        # matching models and rates
    harness-usage --last week --what-if claude-opus-5.5
    harness-usage --last week --what-if gpt-6.2-sol,claude-sonnet-5.5,gemini-4-neon
    harness-usage --last month --what-if openai/gpt-6.2-sol --what-if anthropic/claude-opus-5.5

`--reference-model` is an alias for `--what-if`. Multiple models print a what-if table. `--rates file.json` adds or overrides models: `model -> [input, cache read, output, cache write or null, long threshold]`, USD per 1M tokens.

## Notes

- API estimate uses the provider and model recorded in each log. What-if reprices the same tokens at the selected model(s). Neither is a bill.
- Missing cache-read/write prices are billed at the input rate. Tool fees and premium tiers are not included.
- Claude org labels come from log metadata; older sessions may show as Unattributed. Use `--claude-profile LABEL=DIR` for extra Claude config roots.
- ChatGPT exports are separate: `--chatgpt-export path.zip`. Token counts appear only if the export has them.
- Run `harness-usage --help` for all options.

## Layout

    harness_usage/cli.py        CLI and text/JSON output
    harness_usage/sources/      Codex, Claude, OpenCode, ChatGPT readers
    harness_usage/pricing.py    provider pricing and OpenRouter catalog
    harness_usage/whatif.py     what-if model lookup and listing
    harness_usage/report.py     aggregation
    harness_usage/config.py     rates, URLs, defaults
    harness_usage/tokens.py     token model and parsers
