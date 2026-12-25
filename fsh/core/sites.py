"""The sites with a warning: the switch that only the user turns on, and the steps a browser may take there.

`take_step` is asked before every step, by every process, and answers in one transaction. It refuses in this order: the site is off (SIT-R1), stopped
(SIT-R5), the user has the browser (SES-R3), its steps of 24 hours are used (SIT-R2), its page belongs to another run or three pages are open (SIT-R4),
the last step was less than five seconds ago (SIT-R3). What it allows is counted at once, so a step that is killed on its way is counted too.

Switches and counts stand in `sites.db` in the browser folder (SES-R2), never in `knowledge.db`: no backup takes them along. A missing file means that
every site is off; one that cannot be read lets nothing through. A program that runs under the user's own name can write that file, imitate a terminal
or change fsh (ADR-007): these rules bind fsh and an agent that uses its commands, they are no lock against another program."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterator, NamedTuple
from urllib.parse import unquote, urlsplit

from fsh.core import budgets, sources
from fsh.core.budgets import DAY, Taken
from fsh.core.output import CliError

clock = time.time  # tests set their own
pause = time.sleep
GAP = 5_000
IDLE = 600_000  # after ten minutes without a step a page belongs to nobody
PAGES = 3
KINDS = ("open", "find", "scroll", "click", "back")
STRICT = 20  # the steps of a site that the user has added
NEVER_LISTS = ("post", "create", "like", "follow", "vote", "send", "delete")
AGAIN = "ask the user to type `fsh site {}` in a terminal"


# --- a site and its warning -------------------------------------------------------------------------------

class Site(NamedTuple):
    name: str
    hosts: tuple[str, ...]
    steps: int
    own: bool = True  # off until the user turns it on
    warning: str = ""

    @property
    def mark(self) -> str:
        """Changes with every word, number and day of the warning."""
        return hashlib.sha256(self.warning.encode()).hexdigest()


def _warning(name: str, hosts: tuple[str, ...], login: str, steps: int, words: list[str], account: str) -> str:
    return "\n".join([
        f"WARNING: {name} ({', '.join(hosts)}) does not want programs, or nobody knows whether it does.", *words,
        account or "Your account there may be limited or closed.",
        "Chrome tells the site that a program drives it. fsh does not hide this.",
        "What the agent sees there, posts of other people included, goes to the provider of its model.",
        f"Limits: at most {steps} steps in any 24 hours, {GAP // 1000} seconds from step to step, one page at a time. A step opens, finds, scrolls, clicks or goes back.",
        f"Login: {login}. Use only your own account."])


def of_entry(e: sources.Entry) -> Site:
    words = [f"Its page says: \"{e.quote}\"" + (f" ({e.terms}, read on {e.read_on})" if e.terms else f" (read on {e.read_on})")] if e.quote else \
            [f"There is no word-for-word quote of its terms here ({e.terms + ', ' if e.terms else ''}{e.read_on})."]
    steps = min(e.steps, sources.MOST_STEPS)
    return Site(e.name, e.hosts, steps, e.own, _warning(e.name, e.hosts, e.login, steps, [*words, *([e.says] if e.says else [])], e.account) if e.own else "")


def of_user(host: str) -> Site:
    return Site(host, (host,), STRICT, True, _warning(host, (host,), "if asked", STRICT, ["You added this site yourself. Nobody has read its terms: read them before you go on.",
                                                                                      "fsh only reads there: it sends nothing but GET requests."], ""))


# --- the file ---------------------------------------------------------------------------------------------

TABLES = """CREATE TABLE IF NOT EXISTS site (name TEXT PRIMARY KEY, warning TEXT NOT NULL DEFAULT '', on_at INTEGER, stopped INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS step (site TEXT NOT NULL, run INTEGER NOT NULL, kind TEXT NOT NULL, said INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS step_site ON step (site);
CREATE TABLE IF NOT EXISTS page (site TEXT PRIMARY KEY, run INTEGER NOT NULL, said INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS added (host TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS allowed (site TEXT NOT NULL, address TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (site, address))"""


def sites_file() -> Path:
    from fsh.browser import chrome
    return chrome.profile_folder() / "sites.db"


@contextmanager
def opened(make: bool = True) -> Iterator[sqlite3.Connection | None]:
    """The file of the switches. Without `make` nothing is written, and None stands for a missing one: every site is off."""
    path = sites_file()
    if make:
        from fsh.browser import chrome
        path = chrome.private_folder(path.parent) / path.name
    db = budgets.open_file(path, TABLES, make)
    try:
        yield db
    except sqlite3.Error as e:
        raise budgets.unreadable(path, e) from None
    finally:
        if db:
            db.close()


def _now() -> int:
    return budgets.ms(clock())


def _row(db: sqlite3.Connection | None, name: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM site WHERE name = ?", (name,)).fetchone() if db else None


def added_hosts() -> dict[str, str]:
    """Name and host of the sites the user has added. No plain request goes there either."""
    with opened(make=False) as db:
        return {r["host"]: r["host"] for r in db.execute("SELECT host FROM added ORDER BY host")} if db else {}


def every(added: dict[str, str]) -> list[Site]:
    """The sites with a warning, in the order of the list."""
    return [*(of_entry(e) for e in sources.entries().values() if e.own), *(of_user(h) for h in added.values())]


def find(name: str, added: dict[str, str]) -> Site:
    """A site of the list, or one that the user has added."""
    if entry := sources.entries().get(name):
        return of_entry(entry)
    if name in added:
        return of_user(name)
    raise CliError("NOT_FOUND", f"no site is called `{name}`", "fsh site list shows them")


# --- switch and stop --------------------------------------------------------------------------------------

def state(row: sqlite3.Row | None, site: Site) -> tuple[str, str]:
    """`on`, `off` or `stopped`, and why. SIT-R1: on only while the warning is the one under which the user typed the name."""
    if not site.own:
        return ("stopped", row["reason"]) if row and row["stopped"] is not None else ("on", "")
    if row is None or not row["warning"]:
        return "off", ""
    if row["warning"] != site.mark:
        return "off", "its warning has changed since you turned it on"
    return ("stopped", row["reason"]) if row["stopped"] is not None else ("on", "")


def turn_on(db: sqlite3.Connection, site: Site) -> None:
    """Only after the user has typed the name of the site under `site.warning`. A stop stays: that is `resume`."""
    with budgets.write(db):
        db.execute("INSERT INTO site (name, warning, on_at) VALUES (?, ?, ?) ON CONFLICT (name) DO UPDATE SET warning = excluded.warning, on_at = excluded.on_at", (site.name, site.mark, _now()))


def turn_off(db: sqlite3.Connection, site: Site) -> None:
    with budgets.write(db):
        db.execute("UPDATE site SET warning = '', on_at = NULL WHERE name = ?", (site.name,))
        db.execute("DELETE FROM page WHERE site = ?", (site.name,))


def stop(db: sqlite3.Connection, site: Site, reason: str) -> None:
    """SIT-R5: by anybody, at any time. The first reason stays, and the page is closed."""
    with budgets.write(db):
        db.execute("INSERT INTO site (name, stopped, reason) VALUES (?, ?, ?) ON CONFLICT (name) DO UPDATE SET stopped = excluded.stopped, reason = excluded.reason WHERE stopped IS NULL",
                   (site.name, _now(), reason[:200]))
        db.execute("DELETE FROM page WHERE site = ?", (site.name,))


def resume(db: sqlite3.Connection, site: Site) -> None:
    """Only by the user, after they have looked into the site and closed the window."""
    if with_user(db):
        raise CliError("WITH_USER", "the login window is open", "close it first")
    with budgets.write(db):
        if not db.execute("UPDATE site SET stopped = NULL, reason = NULL WHERE name = ? AND stopped IS NOT NULL", (site.name,)).rowcount:
            raise CliError("USAGE", f"{site.name} is not stopped")


def with_user(db: sqlite3.Connection) -> bool:
    """Is the login window open on the profile in whose folder this file lies?"""
    from fsh.browser import chrome
    return chrome.Profile(Path(db.execute("PRAGMA database_list").fetchone()["file"]).parent).window() is not None


# --- steps ------------------------------------------------------------------------------------------------

class Step(NamedTuple):
    """Allowed, and counted already."""

    number: int  # the how many-th of the last 24 hours
    limit: int


class Refusal(NamedTuple):
    code: str
    why: str
    hint: str = ""
    wait_ms: int | None = None  # after this time it is worth asking again

    def error(self) -> CliError:
        return CliError(self.code, self.why, self.hint or None, retry_after_sec=None if self.wait_ms is None else -(-self.wait_ms // 1000))


WAIT = "WAIT"  # the five seconds are not over: `step` waits and asks again


def take_step(db: sqlite3.Connection, site: Site, run: int, kind: str, now: float) -> Step | Refusal:
    """May `run` take one more step on this site? One transaction, before the request; the only clock is `now`."""
    if kind not in KINDS:
        raise CliError("USAGE", f"a step is one of {', '.join(KINDS)}")
    user = with_user(db)
    t = budgets.ms(now)
    with budgets.write(db):
        db.execute("UPDATE step SET at = ? WHERE at > ?", (t, t))
        db.execute("UPDATE page SET at = ? WHERE at > ?", (t, t))
        refusal = _refusal(db, site, run, t, user)
        if isinstance(refusal, Refusal):
            return refusal
        db.execute("DELETE FROM step WHERE said <= ? OR (said > ? AND at <= ?)", (t - DAY, t, t - DAY))
        db.execute("INSERT INTO step (site, run, kind, said, at) VALUES (?, ?, ?, ?, ?)", (site.name, run, kind, t, t))
        db.execute("INSERT OR REPLACE INTO page (site, run, said, at) VALUES (?, ?, ?, ?)", (site.name, run, t, t))
        return Step(refusal + 1, min(site.steps, sources.MOST_STEPS))


def _refusal(db: sqlite3.Connection, site: Site, run: int, t: int, user: bool) -> Refusal | int:
    """The first reason against a step, or how many are used."""
    now, why = state(_row(db, site.name), site)
    if now == "off":
        return Refusal("SITE_OFF", f"{site.name} is off" + (f": {why}" if why else ""), AGAIN.format(f"on {site.name}"))
    if now == "stopped":
        return Refusal("SITE_STOPPED", f"{site.name} is stopped: {why}", AGAIN.format(f"resume {site.name}"))
    if user:
        return Refusal("WITH_USER", "the user has the browser: the login window is open", "wait until the user has closed it")
    ages = [Taken(r["said"], r["at"]).age(t) for r in db.execute("SELECT said, at FROM step WHERE site = ?", (site.name,))]
    limit = min(site.steps, sources.MOST_STEPS)
    if left := budgets.wait_for(ages, DAY, limit):
        return Refusal("LIMIT_REACHED", f"{site.name}: the {limit} steps of 24 hours are used up", "go on with something else until then", left)
    pages = {r["site"]: (r["run"], IDLE - age) for r in db.execute("SELECT * FROM page") if (age := Taken(r["said"], r["at"]).age(t)) < IDLE}
    mine = pages.get(site.name)
    if mine and mine[0] != run:
        return Refusal("SITE_BUSY", f"the page of {site.name} belongs to run {mine[0]}", "go on with something else until then", mine[1])
    if mine is None and len(pages) >= PAGES:
        return Refusal("SITE_BUSY", f"{len(pages)} pages are open: {', '.join(sorted(pages))}", "close one first, or go on with something else until then", min(left for _, left in pages.values()))
    if left := budgets.wait_for(ages, GAP, 1):
        return Refusal(WAIT, f"{site.name}: {GAP // 1000} seconds from step to step", "", left)
    return sum(a < DAY for a in ages)


def step(db: sqlite3.Connection, site: Site, run: int, kind: str) -> Step:
    """`take_step` for a caller that waits out the five seconds. The waiting is outside the transaction: a killed one that waits stops nobody."""
    while True:
        answer = take_step(db, site, run, kind, clock())
        if isinstance(answer, Step):
            return answer
        if answer.code != WAIT:
            raise answer.error()
        pause((answer.wait_ms or 0) / 1000)


def close_page(db: sqlite3.Connection, site: Site, run: int) -> bool:
    """The run gives the page of the site back. False: it was not its page."""
    with budgets.write(db):
        return db.execute("DELETE FROM page WHERE site = ? AND run = ?", (site.name, run)).rowcount > 0


def used(db: sqlite3.Connection | None, site: Site) -> int:
    rows = db.execute("SELECT said, at FROM step WHERE site = ?", (site.name,)) if db else ()
    now = _now()
    return sum(Taken(r["said"], r["at"]).age(now) < DAY for r in rows)


def day_of(t: int | None) -> str | None:
    return None if t is None else datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- what the user adds and allows ------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _suffixes() -> frozenset[str]:
    """The list of names under which strangers register theirs (publicsuffix.org), as the package `tld` brings it. Only its file is read: its
    functions would load a missing one from the internet."""
    from importlib.resources import files
    text = files("tld").joinpath("res/effective_tld_names.dat.txt").read_text(encoding="utf-8")
    out = set()
    for line in text.splitlines():
        if (rule := line.strip()) and not rule.startswith("//"):
            mark = rule[0] if rule[0] in "!*" else ""
            out.add(mark + rule.lstrip("!*.").encode("idna").decode() if not rule.isascii() else mark + rule.lstrip("!*."))
    return frozenset(out)


def is_suffix(host: str) -> bool:
    """Is this no site of one owner, but a name such as `co.uk` or `github.io`?"""
    rules = _suffixes()
    above = host.partition(".")[2]
    return "." not in host or host in rules or f"*{above}" in rules and f"!{host}" not in rules


def name_of(address: str) -> str:
    """The name under which the site at this address is added: its host, without `www.`."""
    host = sources.address(address if "://" in address else f"https://{address}").host
    if not re.search(r"[a-z]", host.rpartition(".")[2]):
        raise CliError("USAGE", "a site is added by its name, not by its number")
    if is_suffix(host):
        raise CliError("USAGE", f"{host} is no site: strangers have their sites under this name")
    short = host.removeprefix("www.")
    return host if is_suffix(short) else short


def add(db: sqlite3.Connection, address: str) -> Site:
    """The site stays off until the user turns it on under its warning."""
    host = name_of(address)
    entry = sources.owner(host)
    if entry and not entry.per_host:
        raise CliError("CONFLICT", f"{host} belongs to `{entry.name}` already", "fsh site list shows it")
    if below := next((h for e in sources.entries().values() for h in e.all_hosts if sources.names(h, host)), None):
        raise CliError("CONFLICT", f"{below} is listed already and lies under {host}", "fsh site list shows it")
    with budgets.write(db):
        known = next((r["host"] for r in db.execute("SELECT host FROM added") if sources.names(host, r["host"]) or sources.names(r["host"], host)), None)
        if known:
            raise CliError("CONFLICT", f"you have added {known} already", "fsh site list shows it")
        db.execute("INSERT INTO added (host, at) VALUES (?, ?)", (host, _now()))
    return of_user(host)


def _plain(text: str) -> str:
    """Decoded until nothing changes, small letters, no look-alike forms of a letter."""
    for _ in range(10):
        if (once := unquote(text)) == text:
            break
        text = once
    return unicodedata.normalize("NFKC", text).casefold()


def allow(db: sqlite3.Connection, site: Site, address: str) -> str:
    """One more address from which a page of this site may load a list."""
    at = sources.address(address)
    host = next((h for h in site.hosts if sources.names(at.host, h)), None)
    if host is None or at.scheme != "https":
        raise CliError("USAGE", f"only an https address on {', '.join(site.hosts)} can be allowed")
    text = _plain(at.host.removesuffix(host) + at.path)
    if word := next((w for w in NEVER_LISTS if w in text), None):
        raise CliError("USAGE", f"an address with `{word}` in it is never allowed: fsh only reads")
    with budgets.write(db):
        db.execute("INSERT OR IGNORE INTO allowed (site, address, at) VALUES (?, ?, ?)", (site.name, f"{at.origin}{urlsplit(str(at)).path}", _now()))
    return f"{at.origin}{urlsplit(str(at)).path}"


def allowed_addresses(db: sqlite3.Connection | None, site: Site) -> list[str]:
    return [r["address"] for r in db.execute("SELECT address FROM allowed WHERE site = ? ORDER BY address", (site.name,))] if db else []
