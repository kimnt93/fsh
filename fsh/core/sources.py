"""The one list of what fsh may read (`config/sources.yaml`), whom an address belongs to, and the counts of the open sources.

An address belongs to the entry that names its host, else to `page`, which counts every host by itself. A site with a warning (class `own`) gets no
plain request, however it is reached: as an address, by a redirect, as a picture (SRC-R5). A list with a mistake is refused as a whole, because an
entry that cannot be read could otherwise fall to `page` and count as open.

The counts stand in `~/.local/state/fsh/sources.db`: one place per user of this computer, for all processes and all home folders, with or without a
`knowledge.db`. When they cannot be read and written, no request goes out."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Mapping, NamedTuple
from urllib.parse import quote, urljoin, urlsplit

from fsh.core import budgets, config, robots
from fsh.core.budgets import DAY, HOUR, Taken
from fsh.core.output import CliError

clock = time.time  # tests set their own
MOST_STEPS = 200
FAILED_ROBOTS = HOUR  # a robots.txt that did not answer is asked again after this time; until then its host is closed


# --- the list ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Fast:
    """The plain requests of an open source."""

    min_gap_ms: int
    per_day: int
    per_hour: int | None = None
    hosts: tuple[str, ...] = ()


class Read(NamedTuple):
    """A list that a page loads with POST: exactly this address, and only while the field of the request says one of these names. Without a field the
    address alone decides."""

    method: str
    address: str
    field: str = ""
    is_: str = ""


@dataclass(frozen=True)
class Entry:
    name: str
    own: bool
    hosts: tuple[str, ...]
    also: tuple[str, ...] = ()
    per_host: bool = False
    fast: Fast | None = None
    steps: int = MOST_STEPS
    login: str = ""
    find: str = ""
    open: tuple[str, ...] = ()
    controls: tuple[str, ...] = ()
    session: tuple[str, ...] = ()
    never: tuple[str, ...] = ()
    reads: tuple[Read, ...] = ()
    terms: str = ""
    read_on: str = ""
    quote: str = ""
    says: str = ""
    account: str = ""

    @property
    def all_hosts(self) -> tuple[str, ...]:
        return (*self.hosts, *self.also, *(self.fast.hosts if self.fast else ()))


ANY = "*"
HOST = re.compile(r"(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
TEXTS = ("login", "find", "terms", "quote", "says", "account")
LISTS = ("hosts", "also", "open", "controls", "session", "never")
FIELDS = {"open": {"class", "hosts", "also", "per", "robots", "steps", "fast", "find", "open", "controls", "never", "reads", "terms", "read_on", "quote", "says"},
          "own": {"class", "hosts", "also", "steps", *TEXTS, *LISTS, "reads", "read_on"}}


def _reads(raw: Any, hosts: tuple[str, ...]) -> tuple[Read, ...]:
    """The listed reads: what stands here is the only thing besides GET that ever leaves the browser, so every part is exact."""
    out = []
    for r in raw if isinstance(raw, list) else [None]:
        if not isinstance(r, dict) or not {"method", "address"} <= set(r) <= {"method", "address", "field", "is"} or not all(isinstance(v, str) and v for v in r.values()):
            raise ValueError("`reads` must be a list of method, address, field and is")
        if r["method"] != "POST":
            raise ValueError("`method` in `reads` must be POST: GET needs no line, and nothing else is a read")
        at = urlsplit(r["address"])
        if at.scheme != "https" or not any(names(at.netloc, h) for h in hosts) or at.query or at.fragment or not at.path.startswith("/"):
            raise ValueError("`address` in `reads` must be a full https address on a host of the entry, without a query")
        if ("field" in r) != ("is" in r):
            raise ValueError("`field` and `is` in `reads` belong together")
        try:
            re.compile(r.get("is", ""))
        except re.error:
            raise ValueError("`is` in `reads` is no pattern") from None
        out.append(Read(r["method"], r["address"], r.get("field", ""), r.get("is", "")))
    return tuple(out)


def _entry(name: Any, raw: Any) -> Entry:
    """One entry, or `ValueError` with what is wrong. Nothing is guessed and nothing passed over."""
    def number(where: Mapping[str, Any], key: str, most: int) -> int:
        value = where.get(key)
        if type(value) is not int or not 1 <= value <= most:
            raise ValueError(f"`{key}` must be a whole number from 1 to {most}")
        return value

    def words(where: Mapping[str, Any], key: str) -> tuple[str, ...]:
        value = where.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise ValueError(f"`{key}` must be a list of texts")
        if key in ("hosts", "also") and (bad := next((h for h in value if not (HOST.fullmatch(h) or h == ANY and name == "page")), None)):
            raise ValueError(f"`{bad}` in `{key}` is not the name of a host in small letters")
        return tuple(value)

    if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9.-]*", name):
        raise ValueError("the name must be of small letters, digits, dots and hyphens")
    if not isinstance(raw, dict) or raw.get("class") not in FIELDS:
        raise ValueError("`class` must be open or own")
    if unknown := sorted(str(k) for k in raw if k not in FIELDS[raw["class"]]):
        raise ValueError(f"unknown field `{unknown[0]}`")
    own = raw["class"] == "own"
    lists = {k: words(raw, k) for k in LISTS}
    if not lists["hosts"]:
        raise ValueError("`hosts` is missing")
    if bad := next((k for k in TEXTS if not isinstance(raw.get(k, ""), str)), None):
        raise ValueError(f"`{bad}` must be a text")
    if raw.get("read_on") is not None and type(raw["read_on"]) is not date:
        raise ValueError("`read_on` must be a day such as 2026-12-25")
    if raw.get("per", "host") != "host" or ("per" in raw) != (ANY in lists["hosts"]):
        raise ValueError("`per: host` belongs to the entry for every other host, and only there")
    if bad := next((p for p in lists["open"] if not re.fullmatch(r"/[^\s?#]*", p)), None):
        raise ValueError(f"`{bad}` in `open` is not the path of a page")
    if bad := next((p for p in lists["never"] if not re.fullmatch(r"/[^\s?#]+|[#.\[][^\s{}]+", p)), None):
        raise ValueError(f"`{bad}` in `never` is neither the path of a page nor a part of one")
    if bad := next((c for c in lists["session"] if not re.fullmatch(r"[\w.-]+", c)), None):
        raise ValueError(f"`{bad}` in `session` is not the name of a cookie")
    if (find := raw.get("find", "")) and not (find.startswith("https://") and find.count("{words}") == 1 and any(names(urlsplit(find).netloc, h) for h in lists["hosts"])):
        raise ValueError("`find` must be an https address on a host of the entry with {words} in it")
    fast = None
    if own:
        if not raw.get("login") or not raw.get("read_on"):
            raise ValueError("`login` and `read_on` are missing")
        steps = number(raw, "steps", MOST_STEPS)
    else:
        if raw.get("robots") is not True:
            raise ValueError("`robots` must be true")
        f = raw.get("fast")
        if not isinstance(f, dict) or (unknown := sorted(str(k) for k in f if k not in ("hosts", "min_gap_ms", "per_hour", "per_day"))):
            raise ValueError(f"unknown field `{unknown[0]}` in `fast`" if isinstance(f, dict) else "`fast` is missing")
        fast = Fast(number(f, "min_gap_ms", DAY), number(f, "per_day", DAY), number(f, "per_hour", DAY) if "per_hour" in f else None, words(f, "hosts"))
        steps = number(raw, "steps", MOST_STEPS) if "steps" in raw else MOST_STEPS
    return Entry(name, own, per_host="per" in raw, fast=fast, steps=steps, read_on=str(raw.get("read_on") or ""), reads=_reads(raw.get("reads", []), (*lists["hosts"], *lists["also"])), **lists, **{k: raw.get(k, "") for k in TEXTS})


def parse(text: str) -> dict[str, Entry]:
    import yaml

    class Loader(yaml.SafeLoader):
        """YAML takes the last of two equal names without a word."""

        def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
            names = [k.value for k, _ in node.value]
            if twice := next((n for n in names if names.count(n) > 1), None):
                raise yaml.constructor.ConstructorError(None, None, f"`{twice}` stands there twice", node.start_mark)
            return super().construct_mapping(node, deep)

    problems: list[dict[str, Any]] = []
    out: dict[str, Entry] = {}
    try:
        raw = yaml.load(text, Loader)  # noqa: S506 - a SafeLoader
    except yaml.YAMLError as e:
        raise broken([{"path": "sources.yaml", "problem": " ".join(str(e).split())}]) from None
    if not isinstance(raw, dict) or not raw:
        raise broken([{"path": "sources.yaml", "problem": "it holds no entries"}])
    owner: dict[str, str] = {}
    for name, fields in raw.items():
        try:
            entry = _entry(name, fields)
        except ValueError as e:
            problems.append({"path": str(name), "problem": str(e)})
            continue
        out[name] = entry
        for host in dict.fromkeys(entry.all_hosts):
            if other := owner.setdefault(host, name) != name and owner[host]:
                problems.append({"path": str(name), "problem": f"`{host}` belongs to `{other}` already"})
    if problems:
        raise broken(problems)
    return out


def broken(problems: list[dict[str, Any]]) -> CliError:
    return CliError("VALIDATION_ERROR", f"the list of sources has a mistake: {problems[0]['path']}: {problems[0]['problem']}",
                    "fsh reads nothing until config/sources.yaml is right again", details=problems)


@lru_cache(maxsize=2)
def _load(path: str) -> dict[str, Entry]:
    try:
        return parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise broken([{"path": "sources.yaml", "problem": f"it cannot be read ({type(e).__name__})"}]) from None


def entries() -> dict[str, Entry]:
    """The list of this package. No setting names another one."""
    return _load(str(config.PACKAGE_ROOT / "config" / "sources.yaml"))


# --- addresses --------------------------------------------------------------------------------------------

def refused(url: str, why: str) -> CliError:
    return CliError("URL_REFUSED", f"{url[:200]} is not read: {why}")


class Address(NamedTuple):
    """An address in one form. The request is built from these parts, never from the text again, so no two readings of it can differ."""

    scheme: str
    host: str
    path: str  # with its query

    def __str__(self) -> str:
        return f"{self.origin}{self.path}"

    @property
    def origin(self) -> str:
        return f"{self.scheme}://[{self.host}]" if ":" in self.host else f"{self.scheme}://{self.host}"


# Not public, whatever the `ipaddress` of this Python says of them: its lists differ between versions.
NOT_PUBLIC = tuple(map(ipaddress.ip_network, (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "192.168.0.0/16",
    "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3", "2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20")))
WITH_IPV4 = tuple(map(ipaddress.ip_network, ("::ffff:0:0/96", "64:ff9b::/96")))  # an IPv4 address stands in the last four bytes


def public(ip: str) -> bool:
    """SRC-R6, for the numeric address that is connected to."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:  # also one that names a network card: fe80::1%eth0
        return False
    if a.version == 6:
        if any(a in n for n in WITH_IPV4):
            a = ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
        elif a not in ipaddress.ip_network("2000::/3"):
            return False
    return a.is_global and not any(a.version == n.version and a in n for n in NOT_PUBLIC)


def host_name(host: str) -> str:
    """The host in the form of the list: small letters, punycode, no dot at the end. `ValueError` when it is none."""
    host = host.lower().removesuffix(".")
    if not host.isascii():
        import idna
        host = idna.encode(host, uts46=True).decode()  # `idna.IDNAError` is a ValueError
    if not HOST.fullmatch(host):
        raise ValueError("it has no full host name")
    return host


def address(url: str, base: Address | None = None) -> Address:
    """What may be asked for at all: http or https, a host name or public numbers, the usual port, and no user name."""
    text = urljoin(str(base), url.strip()) if base else url.strip()
    if re.search(r"[\x00-\x1f\x7f\\]", text):
        raise refused(repr(url), "it has a sign that no address has")
    try:
        parts = urlsplit(text)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        raise refused(url, "it is not an address") from None
    if parts.scheme not in ("http", "https"):
        raise refused(url, "only http and https are read")
    if "@" in parts.netloc:
        raise refused(f"{parts.scheme}://…@{host}", "it has a user name in it")
    if port not in (None, 80 if parts.scheme == "http" else 443):
        raise refused(url, f"port {port} is not the usual one")
    if parts.netloc.startswith("[") or re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host.removesuffix(".").rpartition(".")[2]):  # numbers, in any way to write them
        if not public(host):
            raise refused(url, "its host is not a public address")
        host = str(ipaddress.ip_address(host))
    else:
        try:
            host = host_name(host)
        except ValueError as e:
            raise refused(url, str(e) or "its host is no name") from None
        if host.rpartition(".")[2] in ("localhost", "local", "internal", "onion"):
            raise refused(url, "its host is not a public address")
    path = quote((parts.path or "/") + (f"?{parts.query}" if parts.query else ""), safe="".join(c for c in map(chr, range(0x21, 0x7F)) if c not in '"<>'))
    return Address(parts.scheme, host, path)


# --- whom an address belongs to ---------------------------------------------------------------------------

class Place(NamedTuple):
    """An open source, or one host of `page`: `key` is what is counted."""

    key: str
    fast: Fast


def names(host: str, listed: str) -> bool:
    return host == listed or host.endswith("." + listed)


def owner(host: str) -> Entry | None:
    """The entry that names this host, or the nearest name above it; `page` only when no entry does."""
    found = [(len(h), e) for e in entries().values() for h in e.all_hosts if h != ANY and names(host, h)]
    return max(found, key=lambda f: f[0])[1] if found else next((e for e in entries().values() if ANY in e.hosts), None)


def place(at: Address, source: str | None = None) -> Place:
    """SRC-R5: whom a plain request to this address counts for. `source`: only this entry is meant."""
    entry = owner(at.host)
    if entry is None:
        raise refused(str(at), "no entry of config/sources.yaml names its host")
    if entry.own:
        raise refused(str(at), f"`{entry.name}` is a site with a warning, and no plain request goes there")
    if source and entry.name != source:
        raise refused(str(at), f"its host belongs to the entry `{entry.name}`, not to `{source}`")
    assert entry.fast
    if not entry.per_host:
        return Place(entry.name, entry.fast)
    from fsh.core import sites
    if own := next((name for name, host in sites.added_hosts().items() if names(at.host, host)), None):
        raise refused(str(at), f"`{own}` is a site with a warning, and no plain request goes there")
    return Place(f"{entry.name}:{at.host}", entry.fast)


# --- the counts -------------------------------------------------------------------------------------------

TABLES = """CREATE TABLE IF NOT EXISTS request (source TEXT NOT NULL, said INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS request_source ON request (source);
CREATE TABLE IF NOT EXISTS day (source TEXT NOT NULL, day INTEGER NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (source, day));
CREATE TABLE IF NOT EXISTS closed (source TEXT PRIMARY KEY, said INTEGER NOT NULL, at INTEGER NOT NULL, status INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS robots (origin TEXT PRIMARY KEY, asked INTEGER NOT NULL, status INTEGER, rules TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS given (address TEXT PRIMARY KEY, etag TEXT NOT NULL, modified TEXT NOT NULL, at INTEGER NOT NULL)"""
GIVEN_FOR = 7 * DAY  # then a page is loaded again as a whole: a server that wrongly says "nothing new" hides nothing for longer


def counts_file() -> Path:
    return budgets.state_folder() / "sources.db"


@contextmanager
def _counts() -> Iterator[sqlite3.Connection]:
    path = counts_file()
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as e:
        raise budgets.unreadable(path, e.strerror) from None
    db = budgets.open_file(path, TABLES)
    assert db
    try:
        with budgets.write(db):
            yield db
    except sqlite3.Error as e:
        raise budgets.unreadable(path, e) from None
    finally:
        db.close()


def _taken(db: sqlite3.Connection, source: str) -> list[Taken]:
    return [Taken(r["said"], r["at"]) for r in db.execute("SELECT said, at FROM request WHERE source = ?", (source,))]


def _count(db: sqlite3.Connection, source: str, now: int) -> int:
    row = db.execute("SELECT n FROM day WHERE source = ? AND day = ?", (source, now // DAY)).fetchone()
    return row["n"] if row else 0


class Wait(NamedTuple):
    """Why not now, and how long until it may go on. `full`: an hour or a day is used up; else it is only the gap."""

    ms: int
    full: str = ""


def verdict(fast: Fast, taken: list[Taken], counted: int, now: int) -> Wait | None:
    """May one more request start now? Pure; the longest wait decides."""
    ages = [t.age(now) for t in taken]
    waits = []
    if budgets.on_day(taken, counted, now) >= fast.per_day:
        late = [DAY - t.age(now) for t in taken if t.said // DAY > now // DAY and t.age(now) < DAY]
        waits.append(Wait(budgets.until_tomorrow(now) if counted >= fast.per_day else min(late), f"{fast.per_day} requests a day"))
    if fast.per_hour and (left := budgets.wait_for(ages, HOUR, fast.per_hour)):
        waits.append(Wait(left, f"{fast.per_hour} requests an hour"))
    if left := budgets.wait_for(ages, fast.min_gap_ms, 1):
        waits.append(Wait(left))
    return max(waits, key=lambda w: (bool(w.full), w.ms), default=None)


def reserve(where: Place) -> Wait | None:
    """SRC-R1 and SRC-R2: writes the next request down, before it is sent, or says how long to wait. One transaction over all processes; the waiting
    is done outside, so a killed one that waits stops nobody."""
    with _counts() as db:
        now = budgets.ms(clock())
        db.execute("UPDATE request SET at = ? WHERE at > ?", (now, now))
        wait = verdict(where.fast, _taken(db, where.key), _count(db, where.key, now), now)
        if wait is None:
            db.execute("DELETE FROM request WHERE said <= ? OR (said > ? AND at <= ?)", (now - DAY, now, now - DAY))  # no window is longer
            db.execute("INSERT INTO request (source, said, at) VALUES (?, ?, ?)", (where.key, now, now))
            db.execute("INSERT INTO day (source, day, n) VALUES (?, ?, 1) ON CONFLICT (source, day) DO UPDATE SET n = n + 1", (where.key, now // DAY))
        return wait


def close(where: Place, status: int) -> None:
    """SRC-R4: the site has refused a plain request."""
    with _counts() as db:
        now = budgets.ms(clock())
        db.execute("INSERT OR REPLACE INTO closed (source, said, at, status) VALUES (?, ?, ?, ?)", (where.key, now, now, status))


def closed(where: Place) -> tuple[int, int] | None:
    """The status with which the source refused, and how many milliseconds it stays closed."""
    with _counts() as db:
        now = budgets.ms(clock())
        row = db.execute("SELECT said, at, status FROM closed WHERE source = ?", (where.key,)).fetchone()
        if row is None:
            return None
        since = Taken(row["said"], row["at"]).seen(now)
        db.execute("UPDATE closed SET at = ? WHERE source = ?", (since.at, where.key))
        left = budgets.wait_for([since.age(now)], DAY, 1)
        return (row["status"], left) if left else None


def keep_robots(origin: str, status: int | None, rules: robots.Rules) -> None:
    with _counts() as db:
        db.execute("INSERT OR REPLACE INTO robots (origin, asked, status, rules) VALUES (?, ?, ?, ?)", (origin, budgets.ms(clock()), status, json.dumps(rules)))


def kept_robots(origin: str) -> tuple[int | None, robots.Rules, int] | None:
    """The status, the lines and how long they still count; None when robots.txt must be asked (again), also when the clock was set back."""
    with _counts() as db:
        now = budgets.ms(clock())
        row = db.execute("SELECT asked, status, rules FROM robots WHERE origin = ?", (origin,)).fetchone()
        if row is None or row["asked"] > now:
            return None
        left = row["asked"] + (FAILED_ROBOTS if robots.usable(row["status"]) is None else DAY) - now
        return (row["status"], json.loads(row["rules"]), left) if left > 0 else None


def _hash(at: Address) -> str:
    """An address can hold a secret, such as that of a private feed, and the file needs only to know it again."""
    return hashlib.sha256(str(at).encode()).hexdigest()


def keep_given(at: Address, etag: str, modified: str) -> None:
    """SRC-R7: what this address gave with its last whole answer. Without either value the older ones are gone too."""
    with _counts() as db:
        now = budgets.ms(clock())
        db.execute("DELETE FROM given WHERE address = ? OR at <= ? OR at > ?", (_hash(at), now - GIVEN_FOR, now))
        if etag or modified:
            db.execute("INSERT INTO given (address, etag, modified, at) VALUES (?, ?, ?, ?)", (_hash(at), etag, modified, now))


def given(at: Address) -> tuple[str, str] | None:
    """`ETag` and `Last-Modified` of exactly this address, while they count."""
    with _counts() as db:
        now = budgets.ms(clock())
        row = db.execute("SELECT etag, modified FROM given WHERE address = ? AND at > ? AND at <= ?", (_hash(at), now - GIVEN_FOR, now)).fetchone()
        return (row["etag"], row["modified"]) if row else None


def used_up(platform: str) -> bool:
    """For the queue: is the hour or the day of the sources behind this platform used up? It writes nothing. `page` counts by host: never."""
    behind = {"paper": ("openalex", "semanticscholar")}.get(platform, (platform,))
    found = [e for e in (entries().get(n) for n in behind) if e and e.fast and not e.per_host]
    db = budgets.open_file(counts_file(), TABLES, make=False) if found else None
    if db is None:
        return False
    try:
        now = budgets.ms(clock())
        waits = [verdict(e.fast, _taken(db, e.name), _count(db, e.name, now), now) for e in found if e.fast]
        return all(w is not None and w.full for w in waits)
    except sqlite3.Error as e:
        raise budgets.unreadable(counts_file(), e) from None
    finally:
        db.close()
