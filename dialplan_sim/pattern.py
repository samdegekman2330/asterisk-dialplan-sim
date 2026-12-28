"""Asterisk extension pattern matching.

Supported syntax (a leading ``_`` marks a pattern):

===========  =====================================================
``X``        any digit 0-9
``Z``        any digit 1-9
``N``        any digit 2-9
``[123]``    any character in the set
``[1-5]``    any character in the range (sets/ranges may combine)
``.``        wildcard: one or more characters
``!``        wildcard: zero or more characters
other        literal character (digits, ``*``, ``#``, letters, ...)
===========  =====================================================

An extension without a leading ``_`` is an exact extension and only
matches itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class PatternError(ValueError):
    """Raised when an extension pattern cannot be parsed."""


@dataclass(frozen=True)
class _Token:
    kind: str  # literal | class | X | Z | N | dot | bang
    text: str  # literal char, or the raw [...] text
    charset: frozenset = field(default=frozenset())

    @property
    def regex(self) -> str:
        if self.kind == "literal":
            return re.escape(self.text)
        if self.kind == "X":
            return "[0-9]"
        if self.kind == "Z":
            return "[1-9]"
        if self.kind == "N":
            return "[2-9]"
        if self.kind == "class":
            return "[" + "".join(re.escape(c) for c in sorted(self.charset)) + "]"
        if self.kind == "dot":
            return ".+"
        if self.kind == "bang":
            return ".*"
        raise AssertionError(self.kind)  # pragma: no cover

    @property
    def specificity(self) -> int:
        """Higher means a more specific (preferred) match."""
        if self.kind == "literal":
            return 100
        if self.kind == "class":
            # A smaller set is more specific.
            return max(51, 90 - len(self.charset))
        if self.kind == "N":
            return 70
        if self.kind == "Z":
            return 60
        if self.kind == "X":
            return 50
        if self.kind == "dot":
            return 10
        return 0  # bang


def _parse_class(raw: str, body: str) -> _Token:
    """Parse the inside of a ``[...]`` character class."""
    if not body:
        raise PatternError(f"empty character class in pattern {raw!r}")
    chars: set[str] = set()
    i = 0
    while i < len(body):
        # A range such as 1-5 (a '-' at either end is a literal '-').
        if i + 2 < len(body) + 0 and i + 2 <= len(body) - 1 and body[i + 1] == "-":
            start, end = body[i], body[i + 2]
            if ord(start) > ord(end):
                raise PatternError(
                    f"reversed range {start}-{end} in pattern {raw!r}"
                )
            for code in range(ord(start), ord(end) + 1):
                chars.add(chr(code))
            i += 3
        else:
            chars.add(body[i])
            i += 1
    return _Token("class", f"[{body}]", frozenset(chars))


@dataclass(frozen=True)
class Pattern:
    """A parsed extension (exact or pattern)."""

    raw: str
    is_pattern: bool
    tokens: tuple = ()
    _regex: re.Pattern = field(default=None, compare=False, repr=False)

    @classmethod
    def parse(cls, raw: str) -> "Pattern":
        raw = raw.strip()
        if not raw:
            raise PatternError("empty extension")
        if not raw.startswith("_"):
            return cls(raw=raw, is_pattern=False)
        body = raw[1:]
        if not body:
            raise PatternError(f"pattern {raw!r} has nothing after '_'")
        tokens: list[_Token] = []
        i = 0
        while i < len(body):
            ch = body[i]
            if ch == "[":
                end = body.find("]", i + 1)
                if end == -1:
                    raise PatternError(f"unterminated '[' in pattern {raw!r}")
                tokens.append(_parse_class(raw, body[i + 1 : end]))
                i = end + 1
            elif ch in "XZN":
                tokens.append(_Token(ch, ch))
                i += 1
            elif ch == ".":
                tokens.append(_Token("dot", ch))
                i += 1
            elif ch == "!":
                tokens.append(_Token("bang", ch))
                i += 1
            else:
                tokens.append(_Token("literal", ch))
                i += 1
        regex = re.compile(
            "".join(t.regex for t in tokens) + r"\Z", re.DOTALL
        )
        return cls(raw=raw, is_pattern=True, tokens=tuple(tokens), _regex=regex)

    def matches(self, extension: str) -> bool:
        if not self.is_pattern:
            return extension == self.raw
        return self._regex.match(extension) is not None

    def sort_key(self) -> tuple:
        """Key for pattern precedence; larger sorts first (best match).

        Rules, in order:
        1. An exact extension beats every pattern.
        2. Compare token by token: a literal beats a character class,
           which beats ``N``, then ``Z``, then ``X``, then ``.``, then
           ``!`` (mirroring Asterisk's preference for the most specific
           pattern). A smaller character class beats a larger one.
        3. An end-of-extension marker (rank 110) is appended so that a
           pattern of exactly the right length beats one ending in a
           wildcard, e.g. ``_X`` beats ``_X!`` for a one-digit number.
        """
        if not self.is_pattern:
            return (1, (110,))
        ranks = tuple(t.specificity for t in self.tokens) + (110,)
        return (0, ranks)


def best_match(candidates, extension: str):
    """Return the candidate whose ``.pattern`` best matches *extension*.

    *candidates* are objects with a ``pattern`` attribute (a
    :class:`Pattern`). Ties keep the order the candidates were given
    in, so callers can express search order (own context before
    included contexts). Returns ``None`` when nothing matches.
    """
    matching = [c for c in candidates if c.pattern.matches(extension)]
    if not matching:
        return None
    # max() keeps the first maximal element, preserving search order.
    return max(matching, key=lambda c: c.pattern.sort_key())
