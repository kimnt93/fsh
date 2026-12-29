"""The guard: which request may leave the browser, and which page may open.

`Rules` decides and is pure; `Guard` puts it between Firefox and the network. Firefox asks before every request and waits, so what the guard does not
let through is never sent: an address or a request that it does not understand, an error in it, a browser that does not answer (BRW-R1). A page that
wants to go somewhere else is stopped, and so is every redirect; `Guard` remembers where it led, and only fsh opens the new page, when `Rules.page`
allows it (BRW-R2). Requests that Firefox would not ask about are taken away from the pages before their first script runs (`START`), and `prove` shows
in this very browser that the asking works, before a page opens (BRW-R6).

The rules know addresses and requests, not sites. A GET that changes something under a harmless name passes: nobody can see that from outside."""

from __future__ import annotations

import json
import re
import secrets
import socket
import time
import unicodedata
from typing import TYPE_CHECKING, Any, Callable, Iterable, NamedTuple, Sequence
from urllib.parse import parse_qsl, unquote, unquote_plus, urljoin, urlsplit

from fsh.core import sources
from fsh.core.output import CliError
from fsh.core.sites import Site
from fsh.core.sources import Read

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Request, Response, Route

clock = time.time  # tests set their own
WEB: tuple[str, int | None] = ("https", None)  # the only way to a site; the tests put their own server here
BODY = 64 * 1024  # a listed read with more than this is not looked through, so it is stopped
QUIET = 0.6  # seconds in which no request starts or ends; then a page counts as loaded
LATE = 6  # seconds; an answer that takes longer is not waited for: it may be a line that the site keeps open
PROOF = 45  # seconds in which Firefox has to ask about the planted request; one that asks sooner is not kept waiting
HOPS = 3  # so many times one step is led on
TRIES = 3  # so many times fsh asks for one address, when Firefox has ended the page before too late for it
FILES = frozenset("7z apk avi bin bz2 csv dmg doc docx epub exe gz ics iso jar mkv mov mp3 mp4 msi odt pdf pkg ppt pptx ps rar rtf tar tgz torrent wav webm xls xlsx xpi xz zip".split())
KINDS = frozenset("document stylesheet image media font script texttrack xhr fetch eventsource manifest other".split())

# Taken away from every page and every frame before its first script runs. The guard sees no WebSocket and not the script of a shared worker or a
# service worker, and a plain worker could open a WebSocket. A window that closes itself sends its last beacons without a question, so no page opens or
# closes one.
START = """(() => {
  for (const name of ['WebSocket', 'WebSocketStream', 'WebTransport', 'RTCPeerConnection', 'SharedWorker', 'Worker']) { try { delete window[name]; } catch (e) {} }
  try { delete ServiceWorkerContainer.prototype.register; } catch (e) {}
  window.open = () => null;
  window.close = () => undefined;
})();"""
# What of it is still there; `prove` asks this in the running browser.
LEFT = """() => ['WebSocket', 'WebSocketStream', 'WebTransport', 'RTCPeerConnection', 'SharedWorker', 'Worker'].filter(n => n in window)
  .concat('ServiceWorkerContainer' in window && 'register' in ServiceWorkerContainer.prototype ? ['register'] : [])
  .concat(['open', 'close'].filter(n => Function.prototype.toString.call(window[n]).includes('[native code]')))"""


# --- words ------------------------------------------------------------------------------------------------

ACTIONS = frozenset("""follow unfollow like unlike dislike react favorite favourite vote upvote downvote unvote join leave subscribe unsubscribe connect friend addfriend invite accept
decline approve confirm reply send compose tweet retweet repost quote share submit create publish upload edit update delete remove destroy save unsave bookmark pin hide mute unmute block
unblock report flag buy purchase checkout cart pay donate tip order logout signout logoff deactivate mutation""".split())
PRIVATE = frozenset("message messages inbox dm chat notifications settings preferences account billing password login signin signup register oauth authorize intent".split())

# Letters of other alphabets that look like ours. NFKC keeps them apart.
LOOK = str.maketrans(dict(tuple(pair) for pair in """аa вb еe гr кk мm нh оo рp сc тt уy хx һh ѕs іi јj ԁd ԛq ԝw ӏl ґr ьb αa βb γy δd εe ηn ιi κk μu νv οo ρp σo τt υu χx ωw օo սu ոn ցg
ıi łl øo đd ɡg ɩi ſs""".split()))
WRITTEN = "|".join(sorted(ACTIONS | PRIVATE, key=len, reverse=True))
START_OF_NAME = re.compile(rf"(?i:({WRITTEN}))(?=$|[A-Z0-9_])")
TWO_WORDS = re.compile(rf"(?i:({WRITTEN}))-[^-]+")


def decoded(text: str, plus: bool = False) -> str:
    """The text as a server could read it: decoded until nothing changes, without invisible letters and accents, look-alikes as ours. Capital letters stay:
    `followUser` is a name of two words."""
    for _ in range(12):
        once = (unquote_plus if plus else unquote)(text)
        if once == text:
            break
        text = once
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Mn", "Cc"))
    return "".join(c if c.isascii() else c.translate(LOOK) if c == c.lower() else c.lower().translate(LOOK).upper() for c in text)


def _found(name: str, words: frozenset[str]) -> str | None:
    name = name.strip("-_ ")
    for m in (START_OF_NAME.match(name), TWO_WORDS.fullmatch(name)):
        if m and m[1].lower() in words:
            return m[1].lower()
    return None


def _names(text: str) -> list[str]:
    """The names in a part of an address. Whatever is no letter, digit, `_` or `-` ends one: also a dot, as in `chat.postMessage` and `follow.php`."""
    return [n for n in re.split(r"[^\w-]+", text) if n]


def action_word(text: str, words: frozenset[str] = ACTIONS) -> str | None:
    """A word that acts, as a whole name or as the start of one."""
    return next((w for n in _names(decoded(text)) if (w := _found(n, words))), None)


def word_in(address: str, words: frozenset[str], below: str = "") -> str | None:
    """The first of these words in an address: a whole part of its path, a whole name or value of its query, or the start of such a name. `below`:
    the labels of the host in front of the listed one."""
    parts = urlsplit(address)
    texts = [below, *decoded(parts.path).split("/"), *decoded(parts.fragment).split("/")]
    for piece in re.split(r"[&;]", f"{parts.query}&{parts.fragment.partition('?')[2]}"):
        for text in piece.split("=", 1):
            plain = decoded(text, plus=True).strip()
            if re.search(r"[/?&;=#]", plain):  # a coded address or a coded query
                texts += re.split(r"[/?&;=#]", plain)
            elif " " not in plain:  # several words are a text, such as a search
                texts.append(plain)
    return next((w for text in texts for n in _names(text) if (w := _found(n, words))), None)


# --- addresses --------------------------------------------------------------------------------------------

class At(NamedTuple):
    host: str
    path: str
    query: str
    url: str


def place(url: str) -> At | str:
    """The address in its parts, or why it is none that a site has."""
    if len(url) > 8000 or re.search(r"[\x00-\x20\x7f\\]", url):
        return "it is no address"
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
        if "@" in parts.netloc:
            return "it has a user name in it"
        if (parts.scheme, port) not in (WEB, (WEB[0], WEB[1] or 443)):
            return f"only {WEB[0]} at its usual port is read"
        host = sources.host_name(host)
    except ValueError:
        return "it is no address"
    return At(host, parts.path or "/", parts.query, url)


def _on(host: str, hosts: Iterable[str]) -> str | None:
    return next((h for h in hosts if sources.names(host, h)), None)


def _path_like(path: str, pattern: str) -> bool:
    """`/{name}/status/{id}`: a part in braces is any one part."""
    regex = "".join("[^/]+" if p.startswith("{") else re.escape(p) for p in re.split(r"(\{[^{}]*\})", pattern))
    return re.fullmatch(regex, path.rstrip("/") or "/") is not None


# --- what may leave ---------------------------------------------------------------------------------------

class Ask(NamedTuple):
    """One request, as the browser describes it."""

    method: str
    url: str
    kind: str = "document"
    page: bool = False  # it opens a page, in the window or in a frame
    ours: bool = True  # it comes from the one page that fsh has opened
    body: bytes | None = None
    content_type: str = ""


class Rules(NamedTuple):
    site: Site
    reads: tuple[Read, ...] = ()
    until: float = float("inf")  # the end of the login

    def page(self, url: str) -> str | None:
        """Why this address must not open as a page, or None. BRW-R2."""
        at = place(url)
        if isinstance(at, str):
            return at
        host = _on(at.host, self.site.hosts)
        if host is None:
            return "it leads to another host"
        path = decoded(at.path)
        if ".." in path.split("/") or "\\" in path:
            return "its path is not plain"
        if self._never(path):
            return "this part of the site is never read"
        if path.rpartition("/")[2].rpartition(".")[2].lower() in FILES and "." in path.rpartition("/")[2]:
            return "it is a file"
        below = at.host.removesuffix(host)
        if word := word_in(url, ACTIONS, below):
            return f"`{word}` in it acts"
        if word := word_in(url, PRIVATE, below):
            return f"`{word}` in it is private"
        if self.site.open and path != "/" and not any(_path_like(path, p) for p in (*self.site.open, urlsplit(self.site.find).path) if p):
            return "it is none of the pages that are read here"
        return None

    def _never(self, path: str) -> bool:
        plain = path.casefold().rstrip("/") + "/"
        return any(plain.startswith(decoded(n).casefold().rstrip("/") + "/") for n in self.site.never if n.startswith("/"))

    def request(self, ask: Ask) -> str | None:
        """Why this request must not leave, or None. Whatever is not understood is a reason. BRW-R1."""
        if clock() >= self.until:
            return "the login has ended"
        if not ask.ours:
            return "it comes from a window that fsh has not opened"
        if ask.kind not in KINDS:
            return f"a request of the kind `{ask.kind[:20]}` is not judged"
        at = place(ask.url)
        if isinstance(at, str):
            return at
        if ask.page:
            if why := self.page(ask.url):
                return why
        else:
            host = _on(at.host, (*self.site.hosts, *self.site.also))
            if host is None:
                return "it goes to another host"
            if self._never(decoded(at.path)):
                return "this part of the site is never read"
            if word := word_in(ask.url, ACTIONS, at.host.removesuffix(host)):
                return f"`{word}` in it acts"
        if ask.method in ("GET", "HEAD", "OPTIONS"):
            return None
        if ask.page or ask.kind not in ("xhr", "fetch"):
            return "it would send something"
        return self._listed(ask, at)

    def _listed(self, ask: Ask, at: At) -> str | None:
        """A list that loads with POST: the exact address, and an operation that is read without doubt."""
        address = f"https://{at.host}{at.path}"
        same = [r for r in (*self.site.reads, *self.reads) if (r.method, r.address) == (ask.method, address)]
        if not same:
            return "it would send something"
        given = operation(ask, at)
        if isinstance(given, str):
            return given
        for r in same:
            if not r.field:
                return None
            name = given.get(r.field)
            if isinstance(name, str) and re.fullmatch(r.is_, name):
                return f"`{word}` in its operation acts" if (word := action_word(name)) else None
        return "its operation is not listed"


def _once(pairs: Sequence[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a field stands there twice")
    return out


def _texts(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    for v in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from _texts(v)


def operation(ask: Ask, at: At) -> dict[str, Any] | str:
    """The fields of a request, or why nobody can say what it does."""
    kind, _, rest = ask.content_type.lower().partition(";")
    if ask.body is None or len(ask.body) > BODY or rest.strip() not in ("", "charset=utf-8", 'charset="utf-8"'):
        return "what it sends cannot be read"
    try:
        text = ask.body.decode("utf-8")
        if kind.strip() == "application/json":
            sent = json.loads(text, object_pairs_hook=_once)
        elif kind.strip() == "application/x-www-form-urlencoded":
            sent = _once(parse_qsl(text, keep_blank_values=True, strict_parsing=True, max_num_fields=200))
        else:
            return "what it sends cannot be read"
        if not isinstance(sent, dict):
            return "it holds more than one operation"
        fields = _once([*parse_qsl(at.query, keep_blank_values=True), *sent.items()])
        for t in _texts(sent):  # a query language that says what it does: the name beside it proves nothing. A form can hold JSON in a field
            inner = _texts(json.loads(t, object_pairs_hook=_once)) if t.lstrip()[:1] in ("{", "[") and _is_json(t) else (t,)
            if any(re.search(r"\b(mutation|subscription)\b", re.sub(r"#[^\n]*", " ", i) + " " + i, re.I) for i in inner):
                return "a text in it says that it changes something"
    except (ValueError, RecursionError):
        return "what it sends cannot be read"
    return fields


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def shown_operation(ask: Ask) -> str:
    """What the user may see of a stopped request: the field that names an operation, never what else is sent."""
    at = place(ask.url)
    given = operation(ask, at) if isinstance(at, At) else ""
    if isinstance(given, dict):
        for name in ("operationName", "operation", "fb_api_req_friendly_name", "op", "action", "method"):
            if isinstance(given.get(name), str) and re.fullmatch(r"[\w.-]{1,120}", given[name], re.A):
                return f"{name}={given[name]}"
    return ""


# --- between Firefox and the network ----------------------------------------------------------------------

class Stopped(NamedTuple):
    method: str
    url: str
    operation: str
    why: str


def too_slow(what: str) -> CliError:
    """No fault of the browser and none of the guard: the work beside it took the time."""
    return CliError("BROWSER_UNAVAILABLE", f"this computer was too slow for the browser, so nothing is opened: {what}", "wait until other work has ended, then try it again: `fsh browser doctor` starts the browser once", retry_after_sec=60)


def _knocked(door: socket.socket) -> bool:
    """Whether somebody has come to this port."""
    try:
        door.accept()[0].close()
        return True
    except BlockingIOError:
        return False


class Guard:
    """Stands between one browser and the network, from its first moment to its last."""

    def __init__(self, context: BrowserContext, site: Site) -> None:
        self.rules = Rules(site)
        self.page: Page | None = None  # the one page of the session
        self.stopped: list[Stopped] = []
        self.sent = 0
        self._open: dict[Request, float] = {}  # what has gone out and has no whole answer yet, and since when
        self.wanted: str | None = None  # where the page or the site wants to go, and has not gone
        self.status: int | None = None  # the last answer to an opened page
        self.there = False  # a page stands in the window
        self.turned: str | None = None  # why the page itself could not go where it wanted
        self._windows: list[Page] = []
        self._opening: str | None = None  # the address that fsh itself is about to open
        self._planted: dict[str, bool] = {}
        self.note: Callable[[Stopped], None] = lambda s: None
        self._context = context
        context.add_init_script(START)
        context.route(re.compile(""), self._asked)
        context.on("page", self._new_page)
        context.on("response", self._answered)
        for end in ("requestfinished", "requestfailed"):
            context.on(end, lambda request: self._open.pop(request, None))  # type: ignore[call-overload]

    # --- the proof

    def prove(self) -> None:
        """BRW-R6: a POST that must not leave. When Firefox does not ask about it, this browser opens nothing. The name stands for this computer itself, and
        fsh holds the port: a request that leaves unasked goes nowhere else, and it is seen there, whenever it comes (BRW-R7)."""
        page = self._context.new_page()
        with socket.create_server(("127.0.0.1", 0)) as nobody:  # it answers nothing
            nobody.setblocking(False)
            address = f"https://fsh-{secrets.token_hex(8)}.localhost:{nobody.getsockname()[1]}/planted"
            ended: list[str] = []

            def failed(request: Request) -> None:
                ended.append(request.url)

            def unasked() -> bool:
                """A request that fsh was asked about and stopped counts as failed, too."""
                return not self._planted[address] and (address in ended or _knocked(nobody))
            self._context.on("requestfailed", failed)
            try:
                self._planted[address] = False
                page.evaluate("a => { fetch(a, {method: 'POST', body: 'x', mode: 'no-cors'}).catch(() => 0) }", address)
                until = time.monotonic() + PROOF
                while not self._planted[address] and not unasked() and time.monotonic() < until:
                    page.wait_for_timeout(20)
                if not self._planted[address]:
                    page.close()  # Firefox may still ask meanwhile; from here on the request cannot leave any more, so what is seen now is the last word
                    if unasked():
                        raise CliError("GUARD_OFF", "the browser sends requests without asking fsh first, so nothing is opened", "`fsh browser doctor` tries it again; report this when it stays")
                    raise too_slow(f"Firefox did not ask about a request within {PROOF} seconds")
                if left := page.evaluate(LEFT):
                    raise CliError("GUARD_OFF", f"pages can send what the guard does not see ({', '.join(map(str, left))[:100]}), so nothing is opened", "report this")
            finally:
                self._context.remove_listener("requestfailed", failed)
                if not page.is_closed():
                    page.close()
                self._planted.clear()
        self.page = self._context.pages[0] if self._context.pages else self._context.new_page()

    # --- every request

    def _asked(self, route: Route) -> None:
        """Exactly one of two things happens: the request goes on as it is, or it ends here. An error here ends it."""
        try:
            ask, top = self._describe(route.request)
            if ask.url in self._planted:
                self._planted[ask.url] = True
                route.abort("aborted")
                return
            why = self.rules.request(ask) if self.page is not None else "no page is open yet"
            if why is None and top and ask.url.partition("#")[0] != self._opening:
                self.wanted = self.wanted or ask.url  # fsh opens it, or nobody
                route.abort("aborted")
                return
            if top and why is None:
                self._opening = None
        except Exception:  # noqa: BLE001 - whatever cannot be judged is stopped
            ask, top, why = Ask("?", "", "?"), False, "it could not be judged"
        if why is None:
            self.sent += 1
            if ask.kind != "eventsource":
                self._open[route.request] = time.monotonic()
            route.continue_()
            return
        route.abort("aborted")
        self._stop(ask, why)
        if top:
            self.turned = why

    def _describe(self, request: Request) -> tuple[Ask, bool]:
        page = request.is_navigation_request()
        try:
            frame = request.frame
            ours, top = frame.page == self.page, frame.parent_frame is None
        except Exception:  # noqa: BLE001 - a window that is just opening has no frame yet
            ours, top = False, page
        method = request.method
        body = request.post_data_buffer if method == "POST" else None
        return Ask(method, request.url, request.resource_type, page, ours, body, request.headers.get("content-type", "") if method == "POST" else ""), page and top

    def _stop(self, ask: Ask, why: str) -> None:
        self.stopped.append(Stopped(ask.method, ask.url, shown_operation(ask), why))
        self.note(self.stopped[-1])

    def _new_page(self, page: Page) -> None:
        """A window that a page opens: its requests are stopped, and `tidy` closes it."""
        self._windows += [page] if self.page is not None and page != self.page else []

    def tidy(self) -> None:
        """Closes the windows that the page has opened. A page can still send something in the moment in which it is closed, and then Firefox asks nobody:
        so each is emptied first, while it still asks."""
        from playwright.sync_api import Error
        while self._windows:
            window = self._windows.pop()
            try:
                window.goto("about:blank", timeout=5_000)
                window.close()
            except Error:  # it has closed itself
                continue

    def leave(self) -> bool:
        """Before the browser ends. False: the page could not be left, and then Firefox must be killed and not closed."""
        from playwright.sync_api import Error
        self.rules = self.rules._replace(until=0.0)
        if self.page is None:
            return True
        try:
            self.tidy()
            self.page.goto("about:blank", timeout=5_000)
            self.page.wait_for_timeout(50)
            return self.page.url == "about:blank" and self._context.pages == [self.page]
        except Error:
            return False

    def _answered(self, response: Response) -> None:
        """Where a redirect of the page leads. Firefox does not follow it."""
        try:
            request = response.request
            if not request.is_navigation_request() or request.frame.page != self.page or request.frame.parent_frame is not None:
                return
            self.status = response.status
            if response.status in (301, 302, 303, 307, 308) and (to := response.headers.get("location")):
                self.wanted = urljoin(response.url, to)
        except Exception:  # noqa: BLE001 - then the redirect leads nowhere
            pass

    # --- what fsh does with it

    def open(self, address: str, before: Callable[[str], None] = lambda address: None) -> str | None:
        """Opens an address in the page, and what it leads on to. Why not, or None. Every address is judged before its request, then `before` is asked."""
        assert self.page
        for _ in range(HOPS + 1):
            for turn in range(TRIES):
                if why := self.rules.page(address):
                    self._stop(Ask("GET", address), why)
                    return why
                if not turn:
                    before(address)
                sent = self.sent
                self._go(address)
                self.settle()
                to, self.wanted = self.wanted, None
                if to is None:
                    return None
                if not self._held_back(address, to, sent):
                    break
            else:
                return "the browser did not open it in time; try it once more"
            address = to
        return "it leads on again and again"

    def _held_back(self, address: str, to: str, sent: int) -> bool:
        """The page before has ended late, and with it the waiting for this one: Firefox asked for the address only after that, and the guard has stopped it as a wish of the
        page. True only when nothing at all has gone out since and no answer has come; else it counts as a hop, as every other address that a page leads to."""
        return to.partition("#")[0] == address.partition("#")[0] and self.sent == sent and self.status is None

    def follow(self, before: Callable[[str], None] = lambda address: None) -> str | None:
        """After a click: opens the page that the click wanted, when it is allowed."""
        to, self.wanted = self.wanted, None
        return self.open(to, before) if to else None

    def _go(self, address: str) -> None:
        from playwright.sync_api import Error
        assert self.page
        self.wanted, self.status, self.there, self._opening = None, None, False, address.partition("#")[0]
        self._open.clear()
        try:
            self.page.goto(address, wait_until="commit", timeout=30_000)
            self.there = self.wanted is None or self.status is not None and not 300 <= self.status < 400
        except Error:  # a redirect, an answer that is no page, or no answer: `status` and `wanted` say which
            pass
        finally:
            self._opening = None

    def settle(self, longest: float = 12) -> None:
        """Until every answer is there and the page has asked for nothing more for a moment. Only here and in a step do its requests go out."""
        assert self.page
        until, seen, since = time.monotonic() + longest, -1, time.monotonic()
        while time.monotonic() < until and self.wanted is None:
            now = self.sent + len(self.stopped)
            if now != seen or any(time.monotonic() - t < LATE for t in self._open.values()):
                seen, since = now, time.monotonic()
            elif time.monotonic() - since > QUIET:
                break
            self.page.wait_for_timeout(50)
        self.tidy()
