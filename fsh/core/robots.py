"""What a site's robots.txt closes (RFC 9309): a pure reader of the file, no request and no clock.

SRC-R3: a path is closed when the file closes it for `fsh`, for everybody (`*`), for `Claude-User` or for `ChatGPT-User`. These are the names
under which an assistant reads a page for its user, so what a site tells them is meant for fsh too, also where it is kinder to `fsh` itself."""

from __future__ import annotations

import re
from typing import Mapping, Sequence
from urllib.parse import quote

NAMES = ("fsh", "claude-user", "chatgpt-user")
SIZE = 500 * 1024  # the first 500 KiB count, as RFC 9309 (2.5) wants at least
REDIRECTS = 5
Rules = Mapping[str, Sequence[tuple[bool, str]]]  # name -> its lines: (allow, pattern)


def _name(value: str) -> str:
    """`Claude-User/1.0 (…)` -> `claude-user`."""
    if value.startswith("*"):
        return "*"
    found = re.match(r"[A-Za-z_-]+", value)
    return found.group().lower() if found else ""


def _same_form(path: str) -> str:
    """One way to write a path, so that `/%7ename`, `/~name` and `/é`, `/%C3%A9` compare as equal (RFC 9309, 2.2.2)."""
    ascii_only = quote(path, safe="".join(map(chr, range(0x21, 0x7F))))
    return re.sub(r"%[0-9A-Fa-f]{2}", lambda m: c if re.fullmatch(r"[A-Za-z0-9._~-]", c := chr(int(m.group()[1:], 16))) else m.group().upper(), ascii_only)


def read(body: bytes) -> dict[str, list[tuple[bool, str]]]:
    """The lines for the names that count for fsh. Groups of the same name are one group; unknown lines are passed over."""
    whole = len(body) <= SIZE
    lines = re.split(r"\r\n|\r|\n", body[:SIZE].decode("utf-8", "replace").removeprefix("\ufeff"))
    out: dict[str, list[tuple[bool, str]]] = {}
    names: set[str] = set()
    heading = False  # the last line that counted was a `User-agent` line
    for line in lines if whole else lines[:-1]:
        key, colon, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not colon:
            continue
        if key == "user-agent":
            names = {*(names if heading else ()), _name(value)}
            heading = True
            for name in names & {"*", *NAMES}:
                out.setdefault(name, [])
        elif key in ("allow", "disallow"):
            heading = False
            if value:  # an empty `Disallow:` closes nothing
                for name in names & {"*", *NAMES}:
                    out[name].append((key == "allow", _same_form(value)))
    return out


def _fits(pattern: str, path: str) -> bool:
    """`*` stands for any text, a `$` at the end for the end of the path."""
    end = pattern.endswith("$")
    first, *more = (pattern[:-1] if end else pattern).split("*")
    if not path.startswith(first):
        return False
    if not more:
        return not end or len(path) == len(first)
    at, last = len(first), more.pop()
    for part in more:
        found = path.find(part, at)
        if found < 0:
            return False
        at = found + len(part)
    return len(path) - len(last) >= at and path.endswith(last) if end else path.find(last, at) >= 0


def _closed_for(lines: Sequence[tuple[bool, str]], path: str) -> bool:
    """The longest line that fits decides; between equals the one that allows."""
    best = max(((len(p), allow) for allow, p in lines if _fits(p, path)), default=(0, True))
    return not best[1]


def closed_for(rules: Rules, path: str) -> str | None:
    """The first name for which this path (with its query) is closed, or None. A name without lines of its own follows `*`, which is asked anyway."""
    path = _same_form(path)
    if path == "/robots.txt":
        return None
    return next((name for name in ("*", *NAMES) if name in rules and _closed_for(rules[name], path)), None)


def usable(status: int | None) -> bool | None:
    """What the answer to robots.txt says: True its lines count, False there are none and all is open, None all is closed (no answer, 500 to 599,
    a redirect that leads nowhere)."""
    if status is None:
        return None
    return True if 200 <= status <= 299 else False if 400 <= status <= 499 else None
