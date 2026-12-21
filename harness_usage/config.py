"""Constants, default rates and time-window helpers."""
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
SOURCES = ("codex", "claude", "opencode")
PRICE_DATE = "2026-12-21"
PRICE_URL = "https://developers.openai.com/api/docs/pricing"
ROUTER_URL = "https://openrouter.ai/api/v1/models"
CLAUDE_URL = "https://platform.claude.com/docs/en/about-claude/pricing"
LAST_DAYS = {"day": 1, "week": 7, "month": 30}

# USD per 1M tokens: fresh input, cache read, output, 5m write, 1h write.
ANTHROPIC_RATES = {
    "claude-fable-5-2": (8, .20, 40, 10, 16),
    "claude-opus-5-5": (4, .20, 20, 5, 8),
    "claude-sonnet-5-5": (2, .10, 10, 2.50, 4),
    "claude-haiku-5-5": (.10, .01, .50, .125, .20),
    "claude-opus-4-6": (5, .50, 25, 6.25, 10),
    "claude-sonnet-4-6": (3, .30, 15, 3.75, 6),
}

# USD per 1M tokens: fresh input, cache read, output, cache write (30m), long threshold.
RATES = {
    "gpt-6.2-sol": (2, .10, 10, 2.50, 272000),
    "gpt-6.2-astra": (8, .40, 40, 10, 272000),
    "gpt-6.1-sol": (2, .10, 10, 2.50, 272000),
    "gpt-6.1-terra": (1, .05, 5, 1.25, 272000),
    "gpt-6-astra": (10, 1, 50, 12.5, 272000),
    "gpt-6-luna": (.10, .01, .50, .125, 0),
    "gpt-5.3-codex": (1.75, .175, 14, None, 0),
    "gpt-5.2-codex": (1.75, .175, 14, None, 0),
    "chat-latest": (5, .50, 30, None, 0),
}


def relative_window(last, since, until, now=None):
    if last:
        if since is not None:
            raise ValueError("--last and --since cannot be combined")
        until = until if until is not None else (now if now is not None else datetime.now(timezone.utc).timestamp())
        since = until - LAST_DAYS[last] * 86400
    return since, until
