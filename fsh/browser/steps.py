"""The steps of a site: by which marks its posts are read, for which pages these marks count, and whether they still fit (contract C10).

A page of steps, `skills/fsh-read/sites/<site>.md`, is part of fsh and only read. What this computer finds out stands in a file of its own beside
`sites.db`: whether the marks were tried here, failures in a row, marks that were learned here, the day of the last check. That file holds no word and no
address of a page.

Three rules stand here (`logic.json`). `read` stores only when enough items of a page are complete (LAY-R1). Two failures in a row on different addresses,
or a wrong item in the check after 30 days, break the steps (LAY-R2). Steps say how to read and never what is allowed: whatever a page of steps names is
asked of `config/sources.yaml` and the guard (LAY-R3).

A mark holds names of tags, attributes and classes, roles, and the few fixed words below. A test id, an id or a text can carry a stranger's name, so no
value of a page fits into this grammar, wherever a mark comes from."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, NamedTuple, Sequence
from urllib.parse import parse_qs, urlsplit

from fsh.browser import clicks, guard
from fsh.core import budgets, config, sites
from fsh.core.output import CliError
from fsh.core.queue import WORDS, name_in  # noqa: F401 - `name_in` belongs to the marks of an author

FIELDS = ("text", "author", "time", "link")
ENOUGH = 80  # of 100 items have to be complete
CHECK_AFTER = 30 * budgets.DAY
SHIPPED = 1000  # the versions of the pages of fsh are lower, those of marks that were learned here are higher
PAGE = "page"  # as the mark of the link: the page shows one post, and its own address is the address of the post


# --- the grammar of a mark --------------------------------------------------------------------------------

ROLES = "article|listitem|list|feed|heading|link|main|region|row|cell|group|note|comment|document|figure|text|paragraph|time|complementary|contentinfo"
PROPERTIES = "author|creator|name|headline|text|articleBody|description|commentText|datePublished|dateCreated|uploadDate|url|mainEntityOfPage"
_TAG = r"[a-z][a-z0-9]{0,30}(?:-[a-z0-9]{1,30}){0,5}"
_PART = rf"""(?:\.[A-Za-z_][\w-]{{0,60}}|\[[a-z][a-z-]{{0,40}}\]|\[role='(?:{ROLES})'\]|\[itemprop='(?:{PROPERTIES})'\]|\[rel~='(?:author|bookmark)'\]
|\[href[\^*]='/(?:@|(?:{"|".join(sorted(WORDS))})/?)?'\]|:nth-of-type\([1-9]\))""".replace("\n", "")
_SIMPLE = rf"(?:{_TAG}{_PART}{{0,4}}|{_PART}{{1,4}})"
_COMPOUND = rf"(?:{_SIMPLE}(?::has\({_SIMPLE}\))?|:has\({_SIMPLE}\))"
SELECTOR = re.compile(rf"{_COMPOUND}(?:(?: > | ){_COMPOUND}){{0,5}}", re.A)
ATTRIBUTE = re.compile(r"[a-z][a-z-]{0,40}")


class Mark(NamedTuple):
    """Where a field stands in an item: the elements that `selector` finds ("": the item itself), and what counts of them: an attribute, or "" for the
    words that a person can see."""

    selector: str
    attribute: str = ""

    def __str__(self) -> str:
        return self.selector + (f"@{self.attribute}" if self.attribute else "")


def mark(field: str, text: Any) -> Mark:
    """One mark in its written form, such as `a:has(time)@href`. ValueError for anything that the grammar does not know."""
    if not isinstance(text, str) or len(text) > 200:
        raise ValueError(f"`{field}` is no mark")
    if field == "link" and text == PAGE:
        return Mark(PAGE)
    selector, at, attribute = text.partition("@") if "'/@'" not in text else _behind(text)
    if not (SELECTOR.fullmatch(selector) or field != "item" and not selector and at):
        raise ValueError(f"the mark of `{field}` may hold only names of tags, attributes and classes, and roles")
    # What a person reads is taken from what a person sees. An attribute counts only where its value is no text: an address, and a time, which is read strictly.
    if at and not (ATTRIBUTE.fullmatch(attribute) and (field in ("time", "link") or field == "author" and attribute == "href")) or field == "link" and not at:
        raise ValueError(f"the mark of `{field}` cannot take `@{attribute[:41]}`" if at else "the mark of `link` must end in an attribute such as `@href`")
    return Mark(selector, attribute)


def _behind(text: str) -> tuple[str, str, str]:
    """`@` stands in `[href^='/@']`, too."""
    selector, at, attribute = text.rpartition("@")
    return (text, "", "") if attribute.startswith("'") else (selector, at, attribute)


# --- a page of steps --------------------------------------------------------------------------------------

class Kind(NamedTuple):
    """One kind of page of a site, such as a timeline: its addresses, the marks of its items, and how many items it has at least."""

    name: str
    addresses: tuple[str, ...]
    item: str
    text: Mark
    author: Mark
    time: Mark
    link: Mark
    least: int

    def marks(self) -> dict[str, str]:
        return {"item": self.item, **{f: str(getattr(self, f)) for f in FIELDS}}


class Steps(NamedTuple):
    site: str
    version: int
    state: str  # draft: nobody has tried it; tested; broken
    kinds: tuple[Kind, ...]
    words: str = ""  # for the agent
    open: tuple[str, ...] = ()  # these three are a help for the agent and allow nothing
    find: str = ""
    controls: tuple[str, ...] = ()
    checked: int | None = None  # when somebody last saw that the marks fit, in milliseconds
    base: int = 0  # the version of the page of fsh on which this rests
    why: str = ""

    @property
    def least(self) -> int:
        """So many complete items make a first run."""
        return max(k.least for k in self.kinds)

    @property
    def learned(self) -> bool:
        return self.version >= SHIPPED

    @property
    def due(self) -> int | None:
        return self.checked + CHECK_AFTER if self.state == "tested" and self.checked is not None else None

    def kind(self, url: str) -> Kind | None:
        """The kind of the page at this address; the first that fits."""
        return next((k for k in self.kinds if any(_fits(p, url) for p in k.addresses)), None)


HEAD = {"version", "state", "tested_on", "open", "find", "controls"}


def _kind(name: str, raw: Any) -> Kind:
    if not re.fullmatch(r"[a-z][a-z_]{0,30}", name) or not isinstance(raw, dict) or set(raw) != {"address", "item", *FIELDS, "min"}:
        raise ValueError(f"`{name[:40]}` is no kind of page: address, item, {', '.join(FIELDS)} and min, and nothing else")
    addresses = raw["address"] if isinstance(raw["address"], list) else [raw["address"]]
    if not addresses or not all(isinstance(a, str) and re.fullmatch(r"https://[a-z0-9.{}-]+/[\w./@{}-]*(\?[\w-]+=\{[a-z]+\})?", a, re.A) for a in addresses):
        raise ValueError(f"`address` of `{name}` must be https addresses with {{name}} for what changes")
    if type(raw["min"]) is not int or not 1 <= raw["min"] <= 50:
        raise ValueError(f"`min` of `{name}` must be a whole number from 1 to 50")
    item = mark("item", raw["item"])
    return Kind(name, tuple(addresses), item.selector, *(mark(f, raw[f]) for f in FIELDS), raw["min"])  # type: ignore[arg-type]


def parse(site: str, text: str) -> Steps:
    """A page of steps: a head for the program between two lines `---`, then words for the agent. Whatever is not understood refuses all of it."""
    import yaml
    m = re.fullmatch(r"---\n(.*?)\n---\n(.*)", text, re.S)
    try:
        head = yaml.safe_load(m[1]) if m else None
    except yaml.YAMLError:
        head = None
    if not m or not isinstance(head, dict):
        raise ValueError("it has no head between two lines `---`")
    if type(head.get("version")) is not int or not 1 <= head["version"] < SHIPPED or head.get("state") not in ("draft", "tested", "broken"):
        raise ValueError(f"`version` is a whole number below {SHIPPED}, and `state` is draft, tested or broken")
    if (type(head.get("tested_on")) is date) != (head["state"] == "tested"):
        raise ValueError("`tested_on` is the day on which a tested page was tried, and stands only there")
    lists = {k: head.get(k, []) for k in ("open", "controls")}
    if not all(isinstance(v, list) and all(isinstance(t, str) and 0 < len(t) <= 200 for t in v) for v in lists.values()) or not isinstance(head.get("find", ""), str):
        raise ValueError("`open` and `controls` are lists of texts, `find` is an address")
    kinds = tuple(_kind(str(k), v) for k, v in head.items() if k not in HEAD)
    if not kinds:
        raise ValueError("it names no kind of page")
    tested = int(datetime.fromisoformat(f"{head['tested_on']}T00:00:00+00:00").timestamp() * 1000) if head["state"] == "tested" else None
    return Steps(site, head["version"], head["state"], kinds, m[2].strip(), tuple(lists["open"]), head.get("find", ""), tuple(lists["controls"]), tested, head["version"],
                 "" if head["state"] != "broken" else "this version of fsh knows no marks that fit")


def folder() -> Path:
    """The pages of this package. No setting names another folder."""
    return config.PACKAGE_ROOT / "skills" / "fsh-read" / "sites"


@lru_cache(maxsize=64)
def _load(path: str, site: str) -> Steps | None:
    try:
        return parse(site, Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise CliError("VALIDATION_ERROR", f"the page of steps of {site} has a mistake: {e}", "fsh reads nothing by it until it is right again") from None


def shipped(site: str) -> Steps | None:
    """The page of steps that came with fsh. None: this site is read by the general rule for every page."""
    return _load(str(folder() / f"{site}.md"), site) if re.fullmatch(r"[a-z][a-z0-9-]*", site) else None


def version(kinds: Sequence[Kind], base: Steps) -> int:
    """The number of a set of marks. That of learned marks is made from the marks themselves, so no number ever means two sets: not after another
    lesson, not after a newer page of fsh, and not when the file of this computer is lost."""
    return base.version if tuple(kinds) == base.kinds else SHIPPED + int(hashlib.sha256(_written(kinds).encode()).hexdigest()[:12], 16)


def _written(kinds: Sequence[Kind]) -> str:
    """In their order: the first kind that fits an address counts."""
    return json.dumps({k.name: {"address": list(k.addresses), **k.marks(), "min": k.least} for k in kinds})


# --- addresses --------------------------------------------------------------------------------------------

def _host(name: str) -> list[str]:
    return name.removeprefix("www.").split(".")


def _fits(pattern: str, url: str) -> bool:
    try:
        p, u = urlsplit(pattern), urlsplit(url)
        there, given = _host(p.hostname or ""), _host(u.hostname or "")
    except ValueError:
        return False
    if len(there) != len(given) or any(a != b and not a.startswith("{") for a, b in zip(there, given)) or not guard._path_like(guard.decoded(u.path), p.path):
        return False
    return all(parse_qs(u.query).get(n) for n in parse_qs(p.query))


def identity(kind: Kind, url: str) -> str:
    """Which page this is, as a hash: its host, its path, and what the address of its kind names in the query. Another query or fragment is the same page."""
    u = urlsplit(url)
    named = {n for p in kind.addresses if _fits(p, url) for n in parse_qs(urlsplit(p).query)}
    said = [".".join(_host(u.hostname or "")), guard.decoded(u.path).rstrip("/"), *(f"{n}={parse_qs(u.query)[n][0]}" for n in sorted(named))]
    return hashlib.sha256("\n".join(said).encode()).hexdigest()[:16]


# --- the time of a post -----------------------------------------------------------------------------------

class When(NamedTuple):
    """A time as the page says it. `exact`: the day, or the moment, that stands there; None when it says less, such as "3 days ago"."""

    exact: str | None
    said: str


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MONTH = r"(?P<month>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_ISO = re.compile(r"(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d(?::\d\d(?:\.\d{1,9})?)?)\s?(Z|[+-]\d\d:?\d\d)?)?(?: (\d{9,10}))?")
_FIRST = r"[\[(]?(?:(?:originally )?(?:submitted|posted|published|premiered|streamed(?: live)?)(?: on)?:? )?"
_DAY = re.compile(rf"{_FIRST}(?:{_MONTH} (?P<day>\d{{1,2}}),? (?P<year>\d{{4}})|(?P<day2>\d{{1,2}}) {_MONTH.replace('month', 'month2')},? (?P<year2>\d{{4}}))(?=$|[\s,;:)\]·•])", re.I)
_UNIT = r"(?:(?-i:s|m|h|d|w|mo|y)|secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|wks?|weeks?|mos|months?|yrs?|years?)"  # "5M" are views, no minutes
_LESS = re.compile(rf"{_FIRST}(?:(?:just )?now|today|yesterday(?: at \d\d?:\d\d(?: ?[ap]m)?)?|(?:about |over )?(?:\d{{1,3}} ?|an? |one ){_UNIT}(?: ago)?|{_MONTH} \d{{1,2}}|{_MONTH.replace('month', 'm2')} \d{{4}})", re.I)


def when(text: str) -> When | None:
    """What this says of a time, or None when it is none. A day is exact only when its year stands there, too; nothing is worked out from "3 days ago"."""
    text = re.sub(r"\s+", " ", text).strip(" ·•")
    if m := _ISO.fullmatch(text):
        try:
            at = datetime.fromisoformat(f"{m[1]}T{m[2] or '00:00'}+00:00")
        except ValueError:
            return None
        zone = m[3] or ("Z" if m[4] and int(at.timestamp()) == int(m[4]) else "")
        said = m[1] + (f"T{m[2]}{zone}" if m[2] else "")
        return When(said, said)
    if m := _DAY.match(text):
        try:
            day = date(int(m["year"] or m["year2"]), MONTHS[(m["month"] or m["month2"])[:3].lower()], int(m["day"] or m["day2"])).isoformat()
        except ValueError:
            return None
        return When(day, day)
    return When(None, text) if len(text) <= 60 and _LESS.fullmatch(text) else None


# --- LAY-R1: enough complete items ------------------------------------------------------------------------

def missing(text: str, author: str, time: str, address: str, opens: Callable[[str], bool]) -> tuple[str, ...]:
    """The fields that an item does not have. A time has to be a time, and a link has to be a page that fsh may open on this site."""
    has = {"text": bool(text.strip()), "author": bool(author.strip()), "time": when(time) is not None, "link": bool(address) and opens(address)}
    return tuple(f for f in FIELDS if not has[f])


def enough(items: Sequence[Sequence[str]], least: int) -> bool:
    """LAY-R1. `items`: of each item on the page the fields that it does not have. Whole numbers, no fraction."""
    complete = sum(not lacks for lacks in items)
    return len(items) >= max(least, 1) and 100 * complete >= ENOUGH * len(items)


# --- LAY-R3: steps allow nothing --------------------------------------------------------------------------

class Help(NamedTuple):
    """What of a page of steps the agent is told: only what the list allows."""

    pages: tuple[str, ...]
    find: str
    controls: tuple[str, ...]
    refused: tuple[str, ...]  # named by the steps, and not allowed


def example(pattern: str) -> str:
    """An address of this pattern, at the place where the browser would open it."""
    u = urlsplit(re.sub(r"\{[a-z]+\}", "ana", pattern))
    port = f":{guard.WEB[1]}" if guard.WEB[1] else ""
    return f"{guard.WEB[0] if u.scheme == 'https' else u.scheme}://{u.netloc}{port}{u.path}" + (f"?{u.query}" if u.query else "")


def allowed(steps: Steps, rules: guard.Rules) -> Help:
    """Whatever the steps name is asked of `config/sources.yaml` and the guard, each time. What they do not allow is not even told."""
    def opens(pattern: str) -> bool:
        return rules.page(example(pattern)) is None

    def shows(name: str) -> bool:
        return clicks.judge({"tag": "button", "names": [name], "visible": True}, rules).do == "click"
    named = tuple(dict.fromkeys([*(a for k in steps.kinds for a in k.addresses), *steps.open]))
    pages, controls = tuple(a for a in named if opens(a)), tuple(c for c in steps.controls if shows(c))
    find = steps.find if steps.find and steps.find == rules.site.find and opens(steps.find) else ""
    return Help(pages, find, controls, (*(a for a in named if a not in pages), *(c for c in steps.controls if c not in controls), *([steps.find] if steps.find and not find else [])))


# --- LAY-R2: what this computer has found out -------------------------------------------------------------

TABLES = """CREATE TABLE IF NOT EXISTS steps (site TEXT PRIMARY KEY, base INTEGER NOT NULL, state TEXT NOT NULL, marks TEXT, checked INTEGER, why TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS failure (site TEXT NOT NULL, page TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (site, page))"""


def steps_file() -> Path:
    """Its name begins like that of the switches, because `fsh site logout --all` keeps what begins so: the marks are no login."""
    return sites.sites_file().with_name("sites.db.steps")


@contextmanager
def opened(make: bool = True) -> Iterator[sqlite3.Connection | None]:
    """Without `make` nothing is written, and None stands for a missing file: then the pages of fsh count as they are."""
    path = steps_file()
    if make:
        path = sites.private_folder(path.parent) / path.name
    db = budgets.open_file(path, TABLES, make)
    try:
        yield db
    except sqlite3.Error as e:
        raise budgets.unreadable(path, e) from None
    finally:
        if db:
            db.close()


def _now(db: sqlite3.Connection | None, page: Steps) -> Steps:
    """The page of fsh, and on it what this computer has found out. A newer page of fsh starts anew: what was found out belongs to the marks before."""
    row = db.execute("SELECT * FROM steps WHERE site = ? AND base = ?", (page.site, page.version)).fetchone() if db else None
    if row is None:
        return page
    kinds = page.kinds
    if row["marks"] is not None:
        try:
            raw = json.loads(row["marks"])
            kinds = tuple(_kind(k, raw[k]) for k in raw)
            if not kinds:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return page._replace(state="broken", why="the marks that were learned here cannot be read")
    return page._replace(state=row["state"], kinds=kinds, version=version(kinds, page), checked=row["checked"], why=row["why"])


def of(site: str) -> Steps | None:
    """The steps of a site as they count now, or None when it has none."""
    page = shipped(site)
    if page is None:
        return None
    with opened(make=False) as db:
        return _now(db, page)


def failures(site: str) -> int:
    with opened(make=False) as db:
        return db.execute("SELECT count(*) FROM failure WHERE site = ?", (site,)).fetchone()[0] if db else 0


def _keep(db: sqlite3.Connection, s: Steps, page: Steps) -> Steps:
    marks = None if s.kinds == page.kinds else _written(s.kinds)
    db.execute("INSERT OR REPLACE INTO steps (site, base, state, marks, checked, why, at) VALUES (?, ?, ?, ?, ?, ?, ?)", (s.site, page.version, s.state, marks, s.checked, s.why, sites._now()))
    return s


def _change(steps: Steps, how: Callable[[sqlite3.Connection, Steps], Steps | None]) -> Steps:
    """One transaction that reads first: two sessions at once lose nothing. `how` gets what counts now, and only while that is still the version with which
    the caller has worked."""
    page = shipped(steps.site)
    assert page
    with opened() as db:
        assert db
        with budgets.write(db):
            now = _now(db, page)
            if now.version != steps.version or (new := how(db, now)) is None or new == now:
                return now
            return _keep(db, new, page)


def failed(steps: Steps, page: str, why: str) -> Steps:
    """`read` found too few complete items on this page (`identity`). The second page in a row breaks the steps."""
    def how(db: sqlite3.Connection, now: Steps) -> Steps | None:
        if now.state == "broken":
            return None
        db.execute("INSERT OR IGNORE INTO failure (site, page, at) VALUES (?, ?, ?)", (now.site, page, sites._now()))
        many = db.execute("SELECT count(*) FROM failure WHERE site = ?", (now.site,)).fetchone()[0]
        return now._replace(state="broken", why=why) if many >= 2 else None
    return _change(steps, how)


def fitted(steps: Steps) -> Steps:
    """A good read: what failed before no longer counts."""
    def how(db: sqlite3.Connection, now: Steps) -> None:
        db.execute("DELETE FROM failure WHERE site = ?", (now.site,))
    return _change(steps, how)


def tried(steps: Steps) -> Steps:
    """A run has stored its least number of complete items and has ended without a stop sign."""
    return _change(steps, lambda db, now: now._replace(state="tested", checked=sites._now(), why="") if now.state == "draft" else None)


def check(steps: Steps, right: bool) -> Steps:
    """The check after 30 days: the agent has pointed at five items again, and the marks gave the same, or not."""
    return _change(steps, lambda db, now: None if now.state != "tested" else now._replace(checked=sites._now()) if right else now._replace(state="broken", why="the check found a wrong item"))


def learned(steps: Steps, kinds: Iterable[Kind]) -> Steps:
    """New marks that passed GAT-R5. They count as a draft until a run has stored something by them."""
    kinds = tuple(kinds)

    def how(db: sqlite3.Connection, now: Steps) -> Steps:
        db.execute("DELETE FROM failure WHERE site = ?", (now.site,))
        page = shipped(now.site)
        assert page
        return now._replace(state="draft", kinds=kinds, version=version(kinds, page), checked=None, why="")
    return _change(steps, how)


def wants(site: str) -> str | None:
    """Why the marks of a site should be worked out again: `broken`, or their check is `due`. None also when its page of steps cannot be read, which no session repairs."""
    try:
        now = of(site)
    except CliError:
        return None
    return None if now is None else "broken" if now.state == "broken" else "due" if now.due is not None and now.due <= sites._now() else None


def broken_since(site: str) -> str | None:
    """Since when the steps of a site do not count any more. They change no more after that but by a try that is right."""
    if (page := shipped(site)) is None:
        return None
    with opened(make=False) as db:
        row = db.execute("SELECT at FROM steps WHERE site = ? AND base = ? AND state = 'broken'", (site, page.version)).fetchone() if db else None
    return sites.day_of(row["at"]) if row else None


def taken_back(site: str, number: int) -> None:
    """The owner has taken back what these steps have read (`fsh improve take-back`): they count as broken, so the site is learned again before it is read."""
    if (now := of(site)) and now.version == number:
        _change(now, lambda db, now: now._replace(state="broken", why="what was read by them was taken back") if now.state != "broken" else None)


def again(site: str) -> None:
    """The user has allowed one more list, so the pages of this site show something else than before: broken steps get another try."""
    if (now := of(site)) and now.state == "broken":
        def how(db: sqlite3.Connection, now: Steps) -> Steps:
            db.execute("DELETE FROM failure WHERE site = ?", (now.site,))
            return now._replace(state="draft", checked=None, why="")
        _change(now, how)


def repair(site: str) -> str:
    return f"`fsh site learn {site}` works out new marks: an agent points at posts on three pages, and nothing is stored meanwhile"


def broken(steps: Steps) -> CliError:
    return CliError("LAYOUT_CHANGED", f"the steps of {steps.site} are broken: {steps.why}. Nothing is read by them", repair(steps.site))


def shown(steps: Steps) -> Mapping[str, Any]:
    """For the lists: state, version, and when somebody should look again."""
    return {"state": steps.state, "version": steps.version, **({"learned_here": True} if steps.learned else {}), **({"why": steps.why} if steps.why else {}),
            **({"check_on": (sites.day_of(steps.due) or "")[:10], "check_due": steps.due <= sites._now()} if steps.due is not None else {})}
