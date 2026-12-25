"""Markdown within a line, as texts of an app's string tables use it: emphasis, code, links."""

from __future__ import annotations

import re
import string
from typing import List, Optional, Tuple

EMPHASIZED, STRONG, CODE, STRUCK = 1, 2, 4, 32             # NSInlinePresentationIntent

Piece = Tuple[str, int, Optional[str]]                     # text, intents, link

_TOKEN = re.compile(r"""\\(?P<escaped>[!-/:-@\[-`{-~])
    | (?P<ticks>`+)
    | (?P<run>\*+|_+|~~?)
    | (?P<open>!?\[)
    | (?P<close>\])
    | <(?P<auto>[a-zA-Z][a-zA-Z0-9+.-]*:[^\s<>]*)>
    | (?P<url>(?<![\w/])(?:https?://|www\.)[^\s<]+)""", re.X)
_TARGET = re.compile(r"""\(\s*(?:<([^<>\n]*)>|((?:[^\s()]|\([^\s()]*\))*))(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)""")


class _Mark:
    """A run of * _ or ~ that may begin or end something."""

    def __init__(self, char: str, count: int, opens: bool, closes: bool):
        self.char, self.count, self.opens, self.closes = char, count, opens, closes
        self.whole = count


def _marks(text: str, m, char: str, count: int) -> _Mark:
    before, after = text[m.start() - 1:m.start()] or " ", text[m.end():m.end() + 1] or " "
    punctuation = string.punctuation
    left = not after.isspace() and (after not in punctuation or before.isspace() or before in punctuation)
    right = not before.isspace() and (before not in punctuation or after.isspace() or after in punctuation)
    if char == "_":
        return _Mark(char, count, left and (not right or before in punctuation), right and (not left or after in punctuation))
    return _Mark(char, count, left, right)


def inline(text: str) -> List[Piece]:
    return [(t, k, u) for t, k, u in _merge(_parse(text))]


def _parse(text: str) -> List[Piece]:
    parts: list = []                                       # [text, intents, link], or a _Mark
    brackets: List[int] = []
    at = 0
    while True:
        m = _TOKEN.search(text, at)
        parts.append([text[at:m.start() if m else len(text)], 0, None])
        if m is None:
            break
        at = m.end()
        if m["escaped"]:
            parts.append([m["escaped"], 0, None])
        elif m["ticks"]:
            end = re.compile(r"(?<!`)" + m["ticks"] + r"(?!`)").search(text, at)
            if end:
                code = text[at:end.start()].replace("\n", " ")
                if code.startswith(" ") and code.endswith(" ") and code.strip():
                    code = code[1:-1]
                parts.append([code, CODE, None])
                at = end.end()
            else:
                parts.append([m[0], 0, None])
        elif m["run"]:
            parts.append(_marks(text, m, m[0][0], len(m[0])))
        elif m["open"]:
            brackets.append(len(parts))
            parts.append([m[0], 0, None])
        elif m["close"]:
            target = _TARGET.match(text, at)
            if brackets and target:
                begin = brackets.pop()
                inside = _emphasis(parts[begin + 1:])
                link = target[1] if target[1] is not None else target[2]
                picture = parts[begin][0] == "!["
                parts[begin:] = [[t, k, u if picture else link] for t, k, u in inside]
                if not picture:
                    brackets.clear()                       # (no links in links)
                at = target.end()
            else:
                if brackets:
                    brackets.pop()
                parts.append(["]", 0, None])
        elif m["auto"]:
            parts.append([m["auto"], 0, m["auto"]])
        else:
            url = m["url"].rstrip("?!.,:*_~'\"")
            while url.endswith(")") and url.count(")") > url.count("("):
                url = url[:-1]
            at = m.start() + len(url)
            parts.append([url, 0, url if "://" in url else "http://" + url])
    return _emphasis(parts)


def _emphasis(parts: list) -> List[list]:
    i = 0
    while i < len(parts):
        end = parts[i]
        if isinstance(end, _Mark) and end.closes and end.count:
            j = next((j for j in range(i - 1, -1, -1) if isinstance(parts[j], _Mark) and parts[j].opens and parts[j].count and
                      parts[j].char == end.char and not ((end.opens or parts[j].closes) and (end.whole + parts[j].whole) % 3 == 0 and
                                                         (end.whole % 3 or parts[j].whole % 3) and end.char != "~")), None)
            if j is not None:
                begin = parts[j]
                both = min(begin.count, end.count) if end.char == "~" else 2 if begin.count > 1 and end.count > 1 else 1
                kind = STRUCK if end.char == "~" else STRONG if both == 2 else EMPHASIZED
                for k in range(j + 1, i):
                    if isinstance(parts[k], _Mark):
                        parts[k] = [parts[k].char * parts[k].count, kind, None]
                    else:
                        parts[k][1] |= kind
                begin.count -= both
                end.count -= both
                continue                                   # (what is left of it may close more)
        i += 1
    return [[p.char * p.count, 0, None] if isinstance(p, _Mark) else p for p in parts]


def _merge(parts: List[list]) -> List[Piece]:
    out: List[Piece] = []
    for text, kind, link in parts:
        if not text:
            continue
        if out and out[-1][1:] == (kind, link):
            out[-1] = (out[-1][0] + text, kind, link)
        else:
            out.append((text, kind, link))
    return out
