"""The cookies of a login, from the file or the paste of the user. Nothing here prints, logs or stores one, and no error tells a word of what was read:
a line, a number, a field, nothing else (IMP-R3).

`read` takes the two forms that name the host of a cookie: the Netscape `cookies.txt` and a JSON list. `choose` keeps what belongs to the site (IMP-R1)
and says whether a living login is among it (IMP-R4). Both are pure."""

from __future__ import annotations

import json
import math
import re
from typing import Any, NamedTuple

from fsh.core import sources
from fsh.core.output import CliError
from fsh.core.sites import Site

DAY = 86400
WITHOUT_END = 30 * DAY  # a cookie that names no end gets one
LONGEST = 400 * DAY  # no browser keeps one for longer
SIZE = 4 * 1024 * 1024
SAME_SITE = {"lax": "Lax", "strict": "Strict", "none": "None", "no_restriction": "None"}
HOW = "export the cookies again as `cookies.txt` (Netscape) or as a JSON list"


class Cookie(NamedTuple):
    host: str  # as the list of sites writes hosts
    below: bool  # also for the names below its host
    path: str
    secure: bool
    http_only: bool
    same_site: str  # "" when nothing was said
    end: float | None  # seconds; None: it names none
    name: str
    value: str

    def __repr__(self) -> str:  # a NamedTuple would print its value in every error
        return f"<cookie of {self.host}>"

    __str__ = __repr__

    def for_browser(self) -> dict[str, Any]:
        """As Playwright wants it."""
        return {"name": self.name, "value": self.value, "domain": ("." if self.below else "") + self.host, "path": self.path, "secure": self.secure, "httpOnly": self.http_only,
                **({"sameSite": self.same_site} if self.same_site else {}), "expires": self.end if self.end is not None else -1}


def broken(where: str, what: str) -> CliError:
    return CliError("VALIDATION_ERROR", f"the export cannot be read: {where}: {what}", HOW)


def end_of(value: object, where: str) -> float | None:
    """The end of a cookie in seconds. The tools write seconds, thousandths or millionths of one, fractions, and 0 or -1 for "with the browser"."""
    if value is None or value == "" or isinstance(value, bool) and not value:
        return None
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value) if isinstance(value, (int, float, str)) else math.nan
    except OverflowError:
        number = math.inf
    except ValueError:
        number = math.nan
    if math.isnan(number):
        raise broken(where, "its end is not a number")
    if number in (0, -1):
        return None
    for much in (1e14, 1e11):  # as seconds: a year above three million, a year above five thousand
        if number >= much and math.isfinite(number):
            return number / (1e6 if much == 1e14 else 1e3)
    return number


def _cookie(where: str, domain: str, below: bool, path: str, secure: bool, http_only: bool, same_site: str, end: object, name: str, value: str) -> Cookie | None:
    """One cookie, or None when its host is no name of a host: it belongs to nobody then."""
    if re.search(r"[\x00-\x1f\x7f;]", name + value) or not name and not value:
        raise broken(where, "the name or the value has a sign that no cookie has")
    try:
        host = sources.host_name(domain.strip().removeprefix("."))
    except ValueError:
        host = ""
    if not path.startswith("/"):
        path = "/"
    until = end_of(end, where)
    return Cookie(host, below, path, secure, http_only, same_site, until, name, value) if host else None


def _netscape(text: str) -> list[Cookie | None]:
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        http_only = line.startswith("#HttpOnly_")
        if http_only:
            line = line.removeprefix("#HttpOnly_")
        elif not line.strip() or line.lstrip().startswith("#"):
            continue
        fields, where = line.split("\t"), f"line {n}"
        if len(fields) == 6:  # an empty value, and the last tab was cut off
            fields.append("")
        if len(fields) != 7:
            raise broken(where, f"it has {len(fields)} fields with tabs between them, not 7")
        domain, below, path, secure, end, name, value = fields
        if below.upper() not in ("TRUE", "FALSE") or secure.upper() not in ("TRUE", "FALSE"):
            raise broken(where, "its second or fourth field is neither TRUE nor FALSE")
        out.append(_cookie(where, domain, below.upper() == "TRUE", path, secure.upper() == "TRUE", http_only, "", end.strip(), name, value))
    return out


def _no_constant(name: str) -> float:
    return math.inf if name == "Infinity" else math.nan


def _json(text: str) -> list[Cookie | None]:
    try:
        found = json.loads(text, parse_constant=_no_constant)
    except (ValueError, RecursionError) as e:
        where = f"line {e.lineno}" if isinstance(e, json.JSONDecodeError) else "the file"
        raise broken(where, "it starts like JSON and is none") from None
    if not isinstance(found, list):
        raise broken("the file", "it is JSON, but not a list of cookies")
    out = []
    for n, c in enumerate(found, 1):
        where = f"cookie {n}"
        if not isinstance(c, dict):
            raise broken(where, "it is no cookie")
        if bad := next((k for k in ("domain", "name", "value") if not isinstance(c.get(k), str)), None):
            raise broken(where, f"`{bad}` is missing or no text")
        if bad := next((k for k in ("secure", "httpOnly", "hostOnly", "session") if not isinstance(c.get(k, False), (bool, type(None)))), None):
            raise broken(where, f"`{bad}` is neither true nor false")
        path, same = c.get("path") or "/", c.get("sameSite")
        if not isinstance(path, str) or not isinstance(same, (str, type(None))):
            raise broken(where, "`path` or `sameSite` is no text")
        end = next((c[k] for k in ("expirationDate", "expires", "expiry") if c.get(k) is not None), None)
        host_only = c["hostOnly"] if isinstance(c.get("hostOnly"), bool) else not c["domain"].startswith(".")
        out.append(_cookie(where, c["domain"], not host_only, path, bool(c.get("secure")), bool(c.get("httpOnly")), SAME_SITE.get((same or "").lower(), ""), None if c.get("session") else end, c["name"], c["value"]))
    return out


class Found(NamedTuple):
    cookies: tuple[Cookie, ...]
    nobodys: int  # with a host that is no name

    def __repr__(self) -> str:
        return f"<{len(self.cookies)} cookies>"


def read(data: bytes) -> Found:
    """All cookies of an export, or an error that says where it is broken and quotes nothing."""
    if len(data) > SIZE:
        raise broken("the file", f"it is larger than {SIZE // 1024 // 1024} MB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise broken("the file", "it is not a text in UTF-8") from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise broken("the file", "it is empty")
    if text.lstrip()[0] in "[{":
        found = _json(text)
    elif "\t" not in text and re.search(r"^\s*(cookie\s*:|[^\s#=;]+=[^\n]*$)", text, re.I | re.M):
        raise broken("the file", "it is a header line, which does not say to which host a cookie belongs")
    else:
        found = _netscape(text)
    if not found:
        raise broken("the file", "it holds no cookies")
    return Found(tuple(c for c in found if c), sum(c is None for c in found))


class Choice(NamedTuple):
    taken: tuple[Cookie, ...]
    left_out: int  # of other hosts
    ended: int
    until: float  # when the login ends

    def __repr__(self) -> str:
        return f"<{len(self.taken)} cookies taken>"


def own(host: str, site: Site) -> bool:
    """IMP-R1: one of the hosts on which pages of the site open, or a name below one. Whole labels, so `notx.com` is no part of `x.com`."""
    return any(sources.names(host, h) for h in site.hosts)


def choose(found: Found, site: Site, now: float) -> Choice:
    """What is stored for this site. IMP-R4: without a living login cookie nothing is, and this fails."""
    mine = [c for c in found.cookies if own(c.host, site)]
    alive = [c._replace(end=now + WITHOUT_END if c.end is None else min(c.end, now + LONGEST)) for c in mine if c.end is None or c.end > now]
    alive = list({(c.name, c.host, c.path): c for c in alive}.values())
    taken = tuple(c._replace(http_only=c.http_only or c.name in site.session) for c in alive)
    left_out, ended = len(found.cookies) - len(mine) + found.nobodys, len(mine) - sum(c.end is None or c.end > now for c in mine)
    if not mine:
        raise CliError("LOGIN_REQUIRED", f"no cookie in this export belongs to {site.name} ({', '.join(site.hosts)})", "log in there, export while the page of the site is open, and try again")
    names = {c.name for c in taken if c.value}
    if missing := [n for n in site.session if n not in names]:
        old = [n for n in missing if any(c.name == n for c in mine)]
        raise CliError("LOGIN_REQUIRED", f"the login of {site.name} is not in this export: the cookie `{missing[0]}` " + ("has ended" if old else "is missing"), "log in there again, then export at once")
    if not taken:
        raise CliError("LOGIN_REQUIRED", f"every cookie of {site.name} in this export has ended", "log in there again, then export at once")
    ends = [float(c.end or 0) for c in taken if not site.session or c.name in site.session]
    return Choice(taken, left_out, ended, min(ends) if site.session else max(ends))


def fits(c: Cookie) -> bool:
    """The conditions that a browser sets for names with these beginnings."""
    return not (c.name.startswith("__Host-") and (not c.secure or c.path != "/" or c.below) or c.name.startswith("__Secure-") and not c.secure)

