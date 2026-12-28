"""The eight tools with which an agent reads a site (contract C11): `open`, `find`, `scroll`, `click` and `back` are steps, `look`, `read` and `done`
load nothing.

Every step is judged first (`guard.py`, `clicks.py`), then counted (`fsh/core/sites.py`), and only then does something leave. An answer is a text for the
agent: words of the page stand between two marks (`outline.py`), everything outside is from fsh, and a refusal is an answer too. `read` stores posts from
the page itself; the agent names their numbers, never a word of them (BRW-R5).

A site with steps (`steps.py`) is read by its marks: `read` stores only complete posts, and only when enough of the page is complete (LAY-R1). When the
marks no longer fit it says so (`LAYOUT_CHANGED`) and stores nothing. Every other site is read by the general rule for every page.

A sign-in page, a check for robots, or an answer that says "too much" ends the session and stops the site for everybody (SES-R5, SIT-R5)."""

from __future__ import annotations

import hashlib
import re
import time
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Callable, Mapping, NamedTuple, Sequence
from urllib.parse import quote, urljoin, urlsplit

from fsh.browser import clicks, firefox, guard, steps
from fsh.browser.outline import Look, Post
from fsh.core import sites, sources
from fsh.core.output import CliError
from fsh.core.sites import Site

if TYPE_CHECKING:
    from fsh.core.cookies import Cookie

GENERAL = 0  # the version of the steps of a text that was read by the general rule for every page
SIGN_IN = frozenset("login signin signup register oauth authorize password account".split())
PATIENCE = 8  # seconds; a page that is built by its scripts can be loaded and still show no post
HANGS = 60  # seconds; then a page counts as hanging, and its browser is ended
NUMBERS = {"type": "array", "items": {"type": "integer", "minimum": 0}, "uniqueItems": True}


def _form(text: str, required: Sequence[str] = (), **fields: Any) -> dict[str, Any]:
    return {"type": "object", "description": text, "properties": fields, "required": list(required), "additionalProperties": False}


class Trouble(NamedTuple):
    """Why a page ends the session."""

    code: str
    why: str


def trouble(browser: firefox.Browser, look: Look | None, refused: str | None) -> Trouble | None:
    """Is this a sign-in page, a check for robots, or a "no" of the site? `refused`: why the guard did not go on."""
    status = browser.guard.status
    word = re.match(r"`(\w+)` in it is private", refused or browser.guard.turned or "")
    if status == 401 or word and word[1] in SIGN_IN or look and look.password:
        return Trouble("LOGIN_EXPIRED", "the site shows its sign-in page")
    if status in (403, 429, 451):
        return Trouble("SITE_STOPPED", f"the site answered with HTTP {status}")
    if look and look.captcha:
        return Trouble("SITE_STOPPED", "the site asks whether a person is there")
    return None


def cookie_notice(browser: firefox.Browser, look: Look | None, refused: str | None) -> bool:
    """Has the site led to its question about cookies instead of the page? Such a page has a host of its own that says so."""
    at = look.address if look else browser.guard.stopped[-1].url if refused and browser.guard.stopped else ""
    return (urlsplit(at).hostname or "").startswith("consent.")


def session_end(browser: firefox.Browser, site: Site) -> float | None:
    """When the login in this browser ends, in seconds, or None when a cookie of it is gone. Only names and ends are read, no value is kept."""
    there = {c["name"]: c.get("expires", -1) for c in browser.context.cookies([f"{guard.WEB[0]}://{h}/" for h in site.hosts])}
    if not site.session:
        return max((e for e in there.values() if e > 0), default=None)
    if any(name not in there for name in site.session):
        return None
    ends = [there[n] for n in site.session if there[n] > 0]
    return min(ends) if ends else sites.clock() + 30 * 86400


def put_in(browser: firefox.Browser, cookies: Sequence[Cookie]) -> int:
    """Gives the cookies to Firefox itself, one by one. How many it took; the text of an error could hold a value, so none is passed on (IMP-R3)."""
    from fsh.core.cookies import fits
    for c in filter(fits, cookies):
        try:
            browser.context.add_cookies([c.for_browser()])  # type: ignore[list-item]
        except Exception:  # noqa: BLE001
            continue
    there = {(c["name"], c["domain"].lstrip("."), c["path"]) for c in browser.context.cookies()}
    return sum((c.name, c.host, c.path) in there for c in cookies)


def keep(browser: firefox.Browser, site: Site) -> float | None:
    """Before the browser ends: a cookie that would end with it gets thirty days, so that the login is there the next time. The new end of the login."""
    later = sites.clock() + 30 * 86400
    for c in browser.context.cookies():
        if c.get("expires", -1) < 0 and any(sources.names(c.get("domain", "").lstrip("."), h) for h in site.hosts):
            try:
                browser.context.add_cookies([{**c, "expires": later}])  # type: ignore[list-item]
            except Exception:  # noqa: BLE001 - its text could hold a value
                continue
    return session_end(browser, site)


def front_page(site: Site) -> str:
    return f"{guard.WEB[0]}://{site.hosts[0]}" + (f":{guard.WEB[1]}" if guard.WEB[1] else "") + "/"


def signed_in(browser: firefox.Browser, site: Site) -> Trouble | None:
    """Opens the front page, once. Why the site does not accept this login, or None."""
    with browser.within(HANGS):
        refused = browser.guard.open(front_page(site))
        browser.check()
        look = None if refused else Look(browser.guard.page, (), 0)  # type: ignore[arg-type]
        if found := trouble(browser, look, refused):
            return found
        status = browser.guard.status
        if refused or status is None or status >= 400:
            return Trouble("LOGIN_REQUIRED", refused or "its front page did not open" + (f" (HTTP {status})" if status else ""))
        return None if session_end(browser, site) else Trouble("LOGIN_REQUIRED", "the site has taken the login away again")


class Reader:
    """One site, one folder, one run. Whoever makes one calls `close`."""

    TOOLS: dict[str, dict[str, Any]] = {
        "open": _form("Open a page of this site by its address. A step.", ["address"], address={"type": "string", "minLength": 1, "maxLength": 500}),
        "find": _form("Search this site for these words. A step.", ["words"], words={"type": "string", "minLength": 1, "maxLength": 100}),
        "scroll": _form("Scroll one screen down; a list may then load more. A step."),
        "click": _form("Follow a link, or press a button that only shows more, by its number in the last look. A step.", ["id"], id={"type": "integer", "minimum": 0}),
        "back": _form("Go back to the page before. A step."),
        "look": _form("Show what stands on the screen, or with all: true on the whole page. Loads nothing.", all={"type": "boolean"}),
        "read": _form("Store posts, or the page itself, by their numbers in the last look. Loads nothing.", ["ids"], ids={**NUMBERS, "minItems": 1, "maxItems": 50}),
        "done": _form("End the session. `next`: numbers of links or posts that are worth a session of their own. Loads nothing.", ["result"],
                      result={"enum": ["found", "nothing_new", "not_readable"]}, next={**NUMBERS, "maxItems": 20}),
    }

    LEARNS = False  # `learn.py` works on a site whose steps are broken, too

    def __init__(self, site: Site, run: int, store: Callable[[dict[str, Any]], str | None]) -> None:
        """Takes the folder of the site and starts its browser; no page opens yet. `store` keeps a ContentRecord and says its id, or None when it was
        there already (`fsh.core.content.add_read`)."""
        self.site, self.run, self._store = site, run, store
        self._items: list[str] = []
        self._result: str | None = None
        self._next: list[str] = []
        self._stopped: str | None = None
        self._last: Look | None = None
        self._number = 0
        self._shown: dict[int, str] = {}  # the numbers of this session that have an address
        self._before: list[str] = []
        self._address = ""
        self._answered = 200  # what the site answered to the page that stands there
        self._closed = False
        self.steps = steps.of(site.name)
        self._whole: set[str] = set()  # the complete posts that this session has stored or found stored
        if self.steps and self.steps.state == "broken" and not self.LEARNS:  # before a step and before a word to a model
            raise steps.broken(self.steps)
        with sites.opened(make=False) as db:
            state, why = sites.state(sites._row(db, site.name), site)
            self._login = sites.login(db, site) if site.own else None
            reads = tuple(sites.allowed_reads(db, site))
        if state != "on":
            raise CliError("SITE_OFF" if state == "off" else "SITE_STOPPED", f"{site.name} is {state}" + (f": {why}" if why else ""), sites.AGAIN.format(f"{'on' if state == 'off' else 'resume'} {site.name}"))
        if self._login and self._login.over(int(sites.clock() * 1000)):
            raise CliError("LOGIN_EXPIRED", f"{site.name}: the login has ended", sites.import_hint(site))
        if site.own and site.login == "needed" and self._login is None:
            raise CliError("LOGIN_REQUIRED", f"{site.name} shows nothing without a login, and none was imported", sites.import_hint(site))
        self._place: AbstractContextManager[firefox.Folder] = firefox.held(site) if site.own else firefox.empty(site)
        folder = self._place.__enter__()
        try:
            with sites.opened() as db:
                assert db
                sites.free_page(db, site)
            self._browser = firefox.start(folder.path, site)
        except BaseException:
            self._place.__exit__(None, None, None)
            raise
        until = self._login.until / 1000 if self._login else float("inf")
        self._browser.guard.rules = guard.Rules(site, reads, until)
        self._browser.guard.note = self._note
        if self.steps:
            self.TOOLS = self._told(self.steps)

    def _told(self, s: steps.Steps) -> dict[str, dict[str, Any]]:
        """The forms of the tools with what this site needs: how it is read, and only what the list allows of it (LAY-R3). No word of a page is in it."""
        tips = steps.allowed(s, self._rules())
        how = "; ".join(filter(None, [f"posts are read on {', '.join(tips.pages)}" if tips.pages else "", f"buttons that only show more: {', '.join(tips.controls)}" if tips.controls else ""]))
        return {**self.TOOLS, "open": {**self.TOOLS["open"], "description": f"{self.TOOLS['open']['description']} About {s.site}: {how}. {s.words}"},
                "read": {**self.TOOLS["read"], "description": "Store posts by their numbers in the last look; only complete ones are stored, and not the page itself. Loads nothing."}}

    # --- the tools

    def call(self, name: str, args: dict[str, Any]) -> str:
        """The answer for the agent. A call that differs from the form of the tool in any way does nothing."""
        from jsonschema import Draft202012Validator
        if name not in self.TOOLS:
            return self._no("USAGE", f"there is no such tool; there are {', '.join(self.TOOLS)}")
        if not isinstance(args, dict) or (bad := next(Draft202012Validator(self.TOOLS[name]).iter_errors(args), None)):
            return self._no("USAGE", f"the arguments of {name} do not have the right form" + (f" ({bad.validator})" if isinstance(args, dict) and bad else ""))
        if self._closed or self._result is not None:
            return self._no("USAGE", "the session is over")
        if self._stopped and name != "done":
            return self._no(self._stopped, "the session has stopped: call done")
        try:
            return getattr(self, f"_{name}")(**args)
        except CliError as e:
            if e.code not in ("CLICK_REFUSED", "URL_REFUSED", "NOT_FOUND"):
                self._stopped = e.code
            return self._no(e.code, e.message + (f". To the user: {e.hint}" if e.code == "LAYOUT_CHANGED" and e.hint else ""))
        except Exception:  # noqa: BLE001 - its text could hold words of the page
            self._stopped = "BROWSER_UNAVAILABLE"
            return self._no("BROWSER_UNAVAILABLE", "the browser does not answer any more: the page hangs, or it has ended")

    def report(self) -> dict[str, Any]:
        """What the session has brought: how many texts were new, the result and the addresses that the agent has named (from the page, for the queue of fsh,
        not for an agent), the code that stopped it, and how many requests were stopped."""
        return {"items": len(self._items), "result": self._result, "next": list(self._next), "stopped": self._stopped, "blocked": len(self._browser.guard.stopped)}

    def close(self) -> None:
        """Ends the browser and gives the folder back. An open source leaves nothing behind."""
        if self._closed:
            return
        self._closed = True
        try:
            if self.steps and self._stopped in (None, "LIMIT_REACHED") and len(self._whole) >= self.steps.least:
                steps.tried(self.steps)
            if self._login and self._stopped not in ("LOGIN_EXPIRED", "BROWSER_UNAVAILABLE"):
                with self._browser.within(10):
                    try:
                        keep(self._browser, self.site)
                    except Exception:  # noqa: BLE001 - the browser has gone; the login that was there stays as it is
                        pass
            self._browser.close()
        finally:
            try:
                self._place.__exit__(None, None, None)
            finally:
                with sites.opened() as db:
                    assert db
                    sites.close_page(db, self.site, self.run)

    # --- steps

    def _open(self, address: str) -> str:
        there = urljoin(self._address or front_page(self.site), address.strip())
        if why := self._rules().page(there):
            raise CliError("URL_REFUSED", f"this address is not opened: {why}")
        return self._step("open", lambda: self._browser.guard.open(there, self._ask))

    def _find(self, words: str) -> str:
        if not self.site.find:
            raise CliError("URL_REFUSED", "fsh knows no search of this site")
        address = self.site.find.replace("{words}", quote(words, safe=""))
        if guard.WEB[1]:
            address = front_page(self.site) + address.split("/", 3)[3]
        if why := self._rules().page(address):
            raise CliError("URL_REFUSED", f"this search is not opened: {why}; search for more than one word")
        return self._step("find", lambda: self._browser.guard.open(address, self._ask))

    def _back(self) -> str:
        if not self._before:
            raise CliError("NOT_FOUND", "there is no page before this one")
        address = self._before[-1]

        def go() -> str | None:
            self._before.pop()
            return self._browser.guard.open(address, self._ask)
        return self._step("back", go)

    def _scroll(self) -> str:
        page = self._on_a_page()

        def go() -> str | None:
            page.evaluate("""() => {
                let e = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
                while (e && !(e.scrollHeight > e.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(e).overflowY))) e = e.parentElement;
                (e && e !== document.body ? e : window).scrollBy(0, innerHeight * 0.85);
            }""")
            self._browser.guard.settle()
            return self._browser.guard.follow(self._ask)
        return self._step("scroll", go)

    def _click(self, id: int) -> str:  # noqa: A002 - the name in the contract
        page = self._on_a_page()
        look = self._last_look()
        piece = look.number.get(id)
        if piece is None or piece.kind != "control" or piece.el is None:
            raise CliError("NOT_FOUND", f"no link or button of the last look has the number {id}")
        verdict = clicks.judge(piece.el, self._rules())
        if not verdict.do:
            raise CliError("CLICK_REFUSED", verdict.why)

        def go() -> str | None:
            if not self._same(look, piece.node, piece.el or {}):
                raise CliError("CLICK_REFUSED", "it has changed since the last look: look again")
            if verdict.do == "open":
                return self._browser.guard.open(verdict.address, self._ask)
            if not clicks.press(look.handle, piece.node, piece.el or {}):
                raise CliError("CLICK_REFUSED", "it has changed since the last look: look again")
            page.wait_for_timeout(50)
            self._browser.guard.settle()
            return self._browser.guard.follow(self._ask)
        return self._step("click", go)

    def _same(self, look: Look, node: int, el: Mapping[str, Any]) -> bool:
        """The second description, judged by the same rule as the first."""
        from fsh.browser.outline import DESCRIBE
        with self._browser.within(HANGS):
            now = look.handle.evaluate("(seen, n) => { " + DESCRIBE + " const el = seen.nodes[n]; return el && el.isConnected ? describe(el) : null; }", node)
        return isinstance(now, dict) and {k: v for k, v in el.items() if k != "_said"} == now and bool(clicks.judge(now, self._rules()).do)

    def _step(self, kind: str, go: Callable[[], str | None]) -> str:
        """One step: counted before anything leaves, looked at afterwards."""
        with sites.opened() as db:
            assert db
            taken = sites.step(db, self.site, self.run, kind)
        browser, was = self._browser, self._address
        blocked = len(browser.guard.stopped)
        browser.guard.status = browser.guard.turned = None
        with browser.within(HANGS):
            refused = go()
            browser.check()
            if browser.guard.there:
                self._await_posts()
            look = self._see() if browser.guard.there else None
            if found := trouble(browser, look, refused):
                self._end(found)
            if cookie_notice(browser, look, refused):
                raise CliError("LOGIN_REQUIRED", f"{self.site.name} asks about cookies before it shows anything, and fsh answers no such question")
        if kind in ("open", "find", "click") and was and look and look.address != was:
            self._before.append(was)
        self._address = look.address if look else ""
        self._keep_login()
        said = [f"step {taken.number} of {taken.limit} in 24 hours"]
        if browser.guard.status is not None:
            self._answered = browser.guard.status
            if self._answered >= 400:
                said.append(f"the site answered with HTTP {self._answered}: there may be no such page")
        if refused:
            said.append(f"the page wanted to go on, and that was not opened: {refused}")
        if (more := len(browser.guard.stopped) - blocked) > 0:
            said.append(f"{more} requests of the page were stopped" + (", so a list may be missing" if any(s.method == "POST" for s in browser.guard.stopped[blocked:]) else ""))
        return "\n".join(filter(None, ["; ".join(said), self._none_found(look) if look else "", look.render(False) if look else "no page is open"]))

    def _none_found(self, look: Look) -> str:
        """An agent that sees no post would go on without a word, and nobody would hear of the new layout. Whether posts stand there only it can see."""
        if look.kind is None or look.posts or self._answered >= 400:
            return ""
        return f"by its marks fsh found no post on this page: when you see posts in it all the same, call read with {look.whole}, the number of the page, and fsh notes that the layout has changed"

    def _await_posts(self) -> None:
        """Gives a page of a known kind time to show its posts. It asks the page for nothing, and what the page asks for goes through the guard."""
        page = self._on_a_page()
        kind = self.steps.kind(page.url) if self.steps else None
        if kind is None or (self._browser.guard.status or 0) >= 400:
            return
        until = time.monotonic() + PATIENCE
        while page.evaluate("s => document.querySelectorAll(s).length", kind.item) < kind.least and time.monotonic() < until:
            page.wait_for_timeout(200)
        self._browser.check()

    def _see(self) -> Look:
        page = self._on_a_page()
        kind = self.steps.kind(page.url) if self.steps else None
        look = Look(page, self.site.never, self._number + 1, self._login.account if self._login else "", kind, lambda a: self._rules().page(a) is None)
        self._number, self._last = look.last, look
        self._shown[look.whole] = look.address
        for n, p in look.number.items():
            to = p.el["href"] if p.el else look.posts[p.post].address
            if to:
                self._shown[n] = str(to)
        return look

    def _end(self, found: Trouble) -> None:
        """Stops the site for every session, and this one."""
        if not self.site.own:
            sources.close(sources.place(sources.address(self._address or front_page(self.site))), self._browser.guard.status or 401)
            raise CliError("LOGIN_REQUIRED", f"{found.why}: this source is left alone for 24 hours")
        with sites.opened() as db:
            assert db
            if found.code == "SITE_STOPPED":
                sites.stop(db, self.site, found.why)
                raise CliError("SITE_STOPPED", f"{self.site.name}: {found.why}. The user looks into the site, then types `fsh site resume {self.site.name}` in a terminal")
            if self._login is None:
                raise CliError("LOGIN_REQUIRED", f"{self.site.name}: {found.why}, and no login was imported. To the user: {sites.import_hint(self.site)}")
            sites.end_login(db, self.site)
        self._browser.guard.rules = self._rules()._replace(until=0.0)
        raise CliError("LOGIN_EXPIRED", f"{self.site.name}: the login has ended. To the user: {sites.import_hint(self.site)}")

    def _keep_login(self) -> None:
        """The site can give its cookies a new end, or take them away."""
        if self._login is None:
            return
        end = session_end(self._browser, self.site)
        if end is None:
            self._end(Trouble("LOGIN_EXPIRED", "the site has taken the login away"))
            return
        if int(end * 1000) != self._login.until:
            self._login = self._login._replace(until=int(end * 1000))
            self._browser.guard.rules = self._rules()._replace(until=end)
            with sites.opened() as db:
                assert db
                sites.move_login(db, self.site, end)

    def _ask(self, address: str) -> None:
        """An open source: its robots.txt and its pace come first, as for every other request to it (SRC-R1 to SRC-R4)."""
        if not self.site.own:
            from fsh.core import http
            http.turn(http.allowed(sources.address(address)))

    # --- without a step

    def _look(self, all: bool = False) -> str:  # noqa: A002 - the name in the contract
        self._on_a_page()
        with self._browser.within(HANGS):
            look = self._see()
            return "\n".join(filter(None, [self._none_found(look), look.render(all)]))

    def _read(self, ids: list[int]) -> str:
        look, said, texts = self._last_look(), [], []
        for n in ids:  # all are looked up before the first is stored
            piece = look.number.get(n)
            if n != look.whole and (piece is None or piece.kind != "post"):
                raise CliError("NOT_FOUND", f"no post of the last look has the number {n}")
            texts.append(look.posts[piece.post] if piece else Post(look.page_text(), "", "", look.address))
        if self.steps:
            if why := self._judge(self.steps, look):
                return why
            texts = [t._replace(missing=("the page itself is not stored here",)) if n == look.whole else t for n, t in zip(ids, texts)]
        for n, post in zip(ids, texts):
            if post.missing:
                said.append(f"{n}: not stored, " + (post.missing[0] if n == look.whole else f"it has no {', no '.join(post.missing)}"))
                continue
            if not post.text:
                said.append(f"{n}: it has no text")
                continue
            record = self._record(post, n == look.whole)
            try:
                kept = self._store(record)
            except CliError as e:  # such as one that the user has forgotten
                said.append(f"{n}: not stored ({e.code})")
                continue
            self._whole.add(record["id"])
            if kept:
                self._items.append(kept)
            said.append(f"{n}: stored" if kept else f"{n}: known already")
        return "\n".join(said)

    def _judge(self, s: steps.Steps, look: Look) -> str | None:
        """LAY-R1 and LAY-R2, before anything is stored: all items of the page count, not only those that the agent has named. Why nothing is, or None."""
        if look.kind is None:
            return self._no("NOT_FOUND", f"nothing was stored: fsh knows how to read posts of {s.site} only on {', '.join(steps.allowed(s, self._rules()).pages) or 'no page'}")
        if self._answered >= 400:  # an error page says nothing about the marks
            return self._no("NOT_FOUND", f"nothing was stored: the site answered with HTTP {self._answered}")
        if steps.enough([p.missing for p in look.posts], look.kind.least):
            now = steps.fitted(s)
        else:
            why = self._too_few(look, look.kind)
            now = steps.failed(s, steps.identity(look.kind, look.address), why)
            if now.state != "broken" and now.version == s.version:
                return self._no("LAYOUT_CHANGED", f"nothing was stored: {why}. Try another page; a second one like this breaks the steps of {s.site}")
        if now.state == "broken" or now.version != s.version:
            raise steps.broken(now) if now.state == "broken" else CliError("LAYOUT_CHANGED", f"the steps of {s.site} were changed meanwhile: nothing was stored")
        return None

    def _too_few(self, look: Look, kind: steps.Kind) -> str:
        """In numbers and fields, with whatever else can be the reason."""
        lacks = [f for p in look.posts for f in p.missing]
        lists = sum(s.method == "POST" for s in self._browser.guard.stopped)
        return "; ".join(filter(None, [
            f"{sum(not p.missing for p in look.posts)} of {len(look.posts)} posts on this page are complete, and it takes {steps.ENOUGH} % of at least {kind.least}",
            ", ".join(f"{lacks.count(f)} have no {f}" for f in steps.FIELDS if f in lacks),
            f"{look.under} more stand in a part of the page that `never` in config/sources.yaml leaves out" if look.under else "",
            f"{lists} requests of its pages that would send something were stopped, so a list may be missing: `fsh site steps {self.site.name}` shows them" if lists else ""]))

    def _record(self, post: Post, page: bool) -> dict[str, Any]:
        """A ContentRecord of what stands on the page. Its id comes from the address of the post itself, else from its words."""
        from fsh.core import ids
        own = post.address if post.address and self._rules().page(post.address) is None and not self._last_look().names_user(post.address) else ""
        said = re.fullmatch(r"\d{4}-\d\d-\d\d(T[\d:.]+(Z|[+-]\d\d:?\d\d)?)?", post.time)
        key = hashlib.sha1("\0".join((self.site.name, post.author, post.time if said or not self.steps else "", post.text)).encode()).hexdigest()[:16]
        return {"id": ids.web_content_id(own) if own else f"web:{key}", "platform": "web", "content_type": "page" if page else "post", "url": ids.canonical_url(own) if own else None,
                "author": {"handle": post.author} if post.author else None, "published_at": post.time if said else None,
                "source": {"id": f"web:site:{self.site.name}", "platform": "web", "kind": "site", "title": self.site.name, "requires_session": self._login is not None},
                "segments": [{"seq": 0, "kind": "page" if page else "post", "locator": {}, "text": post.text}], "fetch_method": "browser",
                "extra": {"browser": {"site": self.site.name, "steps_version": self.steps.version if self.steps else GENERAL}, **({"time_said": post.time} if self.steps and not said else {})}}

    def _done(self, result: str, next: Sequence[int] = ()) -> str:  # noqa: A002 - the name in the contract
        rules, found = self._rules(), []
        for n in next:
            address = self._shown.get(n)
            if address is None:
                raise CliError("NOT_FOUND", f"no link or post of this session has the number {n}")
            if rules.page(address) is None and address not in found and not self._last_look().names_user(address):
                found.append(address)
        self._result, self._next = result, found
        return "the session is over"

    # --- small things

    def _rules(self) -> guard.Rules:
        return self._browser.guard.rules

    def _note(self, stopped: guard.Stopped) -> None:
        with sites.opened() as db:
            assert db
            sites.note_stopped(db, self.site, stopped.method, stopped.url, stopped.operation, stopped.why)

    def _on_a_page(self) -> Any:
        if self._browser.guard.page is None or not self._browser.guard.there:
            raise CliError("NOT_FOUND", "no page is open: open one first")
        return self._browser.guard.page

    def _last_look(self) -> Look:
        if self._last is None:
            raise CliError("NOT_FOUND", "nothing was looked at yet")
        return self._last

    def _no(self, code: str, why: str) -> str:
        return f"REFUSED {code}: {why}"

