"""Token accounting model and per-source token parsers."""
from dataclasses import dataclass

from .util import num, obj


@dataclass(frozen=True)
class Tokens:
    fresh: int = 0
    read: int = 0
    write: int = 0
    output: int = 0
    reasoning: int = 0
    cache_write_hour: int = 0

    @property
    def input(self):
        return self.fresh + self.read + self.write

    @property
    def total(self):
        return self.input + self.output

    def vals(self):
        return self.fresh, self.read, self.write, self.output, self.reasoning, self.cache_write_hour

    def __add__(self, other):
        return Tokens(*(x + y for x, y in zip(self.vals(), other.vals())))

    def json(self):
        return dict(input=self.input, input_uncached=self.fresh, cache_read=self.read,
                    cache_write=self.write, output=self.output, reasoning=self.reasoning,
                    cache_write_1h=self.cache_write_hour, total=self.total)


def diff(new, old):
    return Tokens(*(max(0, x - y) for x, y in zip(new.vals(), old.vals())))


def codex_tokens(p, includes=True):
    i, r, w, o, q = (num(p.get(k)) for k in (
        "input_tokens", "cached_input_tokens", "cache_write_input_tokens",
        "output_tokens", "reasoning_output_tokens"))
    return Tokens(max(0, i - r - w), min(i, r), min(max(0, i - r), w), o if includes else o + q, q)


def claude_tokens(p):
    return Tokens(*(num(p.get(k)) for k in (
        "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
        "output_tokens")), num(obj(p.get("output_tokens_details")).get("thinking_tokens")),
                  min(num(p.get("cache_creation_input_tokens")),
                      num(obj(p.get("cache_creation")).get("ephemeral_1h_input_tokens"))))


def open_tokens(p):
    c = obj(p.get("cache"))
    q = num(p.get("reasoning"))
    return Tokens(num(p.get("input")), num(c.get("read")), num(c.get("write")),
                  num(p.get("output")) + q, q)
