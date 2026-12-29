"""The one client of fsh for plain requests to open sources. It only asks (GET), and `get` puts five questions before every request, the first one,
a repeated one and each redirect alike:

1. Whose address is it? A site with a warning, an unusual or a private address is refused (SRC-R5, SRC-R6).
2. Has this source refused a request in the last 24 hours? (SRC-R4)
3. Does its robots.txt allow the path? (SRC-R3)
4. Is its gap over, and is something left of its hour and its day? (SRC-R1, SRC-R2) A gap is waited for, a used-up day is an error.
5. Is the numeric address that the name leads to a public one? (SRC-R6)

Nothing here comes from the environment: no proxy, no `~/.netrc`, no key. A request carries the address, what kind of answer is wanted, and the name
of fsh. There is no cookie, and no way to add a header. A reader that wants only what is new passes the mark of the last answer; the client then sends
back the `ETag` or the `Last-Modified` that this address gave with it (SRC-R7)."""

from __future__ import annotations

import hashlib
import logging
import re
import socket
import ssl
import time
import zlib
from email.utils import parsedate_to_datetime
from functools import lru_cache
from typing import IO, Any, Callable, Iterable

import httpcore
import httpx

from fsh.core import robots, sources
from fsh.core.output import CliError
from fsh.core.sources import Address, Place

log = logging.getLogger("fsh.http")
USER_AGENT = "fsh/2.0 (+https://github.com/lazyquant-org/fsh)"
ACCEPT = "application/json, text/html;q=0.9, */*;q=0.8"
REDIRECTS = 10
MB = 1024 * 1024
LONGEST_WAIT = 600  # seconds one call waits for its turn, when many want the same source
pause = time.sleep  # tests set their own


# --- the connection ---------------------------------------------------------------------------------------

def public_addresses(host: str, port: int) -> list[tuple[str, int]]:
    """The numeric addresses behind a name, without those that are not public."""
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise httpcore.ConnectError(f"no address for {host}") from e
    good = [(str(f[4][0]), port) for f in found if sources.public(str(f[4][0]))]
    if not good:
        raise sources.refused(host, "its name leads to an address that is not public")
    return list(dict.fromkeys(good))


class _Backend(httpcore.SyncBackend):
    """Looks the name up once and connects to the number it has checked, so a name that changes its answer in between leads nowhere else."""

    def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None, socket_options: Iterable[Any] | None = None) -> httpcore.NetworkStream:
        failure: Exception | None = None
        for ip, number in public_addresses(host, port):
            try:
                stream = super().connect_tcp(ip, number, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                failure = e
                continue
            reached = stream.get_extra_info("server_addr")
            if not reached or reached[0] != ip:
                stream.close()
                raise sources.refused(host, "the connection leads to another address")
            return stream
        assert failure
        raise failure


@lru_cache(maxsize=1)
def _tls() -> ssl.SSLContext:
    """The certificate must be good for the name in the address. Built by hand: `ssl.create_default_context` reads the environment."""
    import certifi
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # checks certificate and name
    context.load_verify_locations(certifi.where())
    context.set_alpn_protocols(["http/1.1"])
    return context


class Cut(Exception):
    """The body is longer than wanted, and the beginning is enough."""


def _send(at: Address, accept: str, limit: int, seconds: float, into: IO[bytes] | None = None, look: Callable[[httpx.Response], object] | None = None, cut: bool = False,
          given: tuple[str, str] | None = None) -> httpx.Response:
    """One request, and nothing else: no question, no repeat, no redirect. `look` sees the head of a good answer before its body is loaded. `given`:
    the `ETag` and the `Last-Modified` of this address."""
    until = time.monotonic() + seconds
    head = [(b"Host", at.origin.partition("://")[2].encode()), (b"User-Agent", USER_AGENT.encode()), (b"Accept", accept.encode()), (b"Accept-Encoding", b"gzip"), (b"Connection", b"close")]
    if given:  # one of them: the date counts only seconds, so it is second best
        head.append((b"If-None-Match", given[0].encode()) if given[0] else (b"If-Modified-Since", given[1].encode()))
    url = httpcore.URL(scheme=at.scheme.encode(), host=at.host.encode(), port=None, target=at.path.encode())
    steps = dict.fromkeys(("connect", "read", "write", "pool"), min(seconds, 60.0))
    with httpcore.ConnectionPool(ssl_context=_tls(), network_backend=_Backend()) as pool, pool.stream("GET", url, headers=head, extensions={"timeout": steps}) as r:
        kept = [(k, v) for k, v in r.headers if k.lower() not in (b"content-encoding", b"content-length", b"transfer-encoding", b"set-cookie")]
        packed = next((v.strip().lower() for k, v in r.headers if k.lower() == b"content-encoding"), b"")
        answer = httpx.Response(r.status, headers=kept, request=httpx.Request("GET", str(at)))
        if look and answer.is_success:
            look(answer)
        if packed not in (b"", b"identity", b"gzip", b"x-gzip"):
            raise httpcore.RemoteProtocolError("the answer is packed in a way that was not asked for")
        body, size = bytearray(), 0
        unpack = zlib.decompressobj(wbits=31) if packed.endswith(b"gzip") else None
        try:
            for part in r.iter_stream():
                while part:
                    if time.monotonic() > until:
                        raise httpcore.ReadTimeout(f"longer than {seconds:.0f} seconds")
                    plain = unpack.decompress(part, 256 * 1024) if unpack else part
                    part = unpack.unconsumed_tail if unpack else b""
                    size += len(plain)
                    if into is not None and answer.is_success:
                        into.write(plain)
                    else:
                        body += plain
                    if size > limit:
                        if cut:
                            raise Cut
                        raise CliError("UNSUPPORTED", f"{at} is larger than {limit // MB} MB, more than fsh loads")
            if unpack:
                if not unpack.eof:
                    raise httpcore.RemoteProtocolError("the packed answer ends too early")
        except Cut:
            pass
        except zlib.error as e:
            raise httpcore.RemoteProtocolError("the packed answer is damaged") from e
    return httpx.Response(r.status, headers=kept, content=bytes(body), request=answer.request)


# --- the questions before a request -----------------------------------------------------------------------

class NoAnswer(CliError):
    """The network or the server failed, also when it was asked again."""


def _seconds(milliseconds: int) -> int:
    return -(-milliseconds // 1000)


def turn(where: Place) -> None:
    """Question 4. Comes back when the request is written down and may start."""
    waited = 0.0
    while wait := sources.reserve(where):
        if wait.full:
            raise CliError("BUDGET_EXHAUSTED", f"{where.key}: fsh sends it at most {wait.full}, and they are used up", "go on with something else until then", retry_after_sec=_seconds(wait.ms))
        if waited > LONGEST_WAIT:
            raise CliError("BUDGET_EXHAUSTED", f"{where.key}: too many are waiting for their turn", "go on with something else until then", retry_after_sec=60)
        pause(wait.ms / 1000)
        waited += wait.ms / 1000


def _ask(where: Place, at: Address, retries: int, **how: Any) -> httpx.Response:
    """The request, again after a failure of the network or the server. Each try waits for its turn and counts."""
    why = ""
    for attempt in range(retries + 1):
        if attempt:
            pause(2.0 ** (attempt - 1))
            if "into" in how and how["into"] is not None:
                how["into"].seek(0)
                how["into"].truncate()
        turn(where)
        try:
            r = _send(at, **how)
        except (httpcore.TimeoutException, httpcore.NetworkError, httpcore.ProtocolError) as e:
            why = type(e).__name__
            log.warning("%s: %s, attempt %d", where.key, why, attempt + 1)
            continue
        if r.status_code < 500 or attempt == retries:
            return r
    raise NoAnswer("RATE_LIMITED", f"{where.key} did not answer ({why})", "retry later", retry_after_sec=60)


def _next(at: Address, r: httpx.Response) -> Address | None:
    """Where a redirect leads, or None when the answer is none."""
    if r.status_code not in (301, 302, 303, 307, 308) or not (to := r.headers.get("location")):
        return None
    there = sources.address(to, base=at)
    if at.scheme == "https" and there.scheme == "http":
        raise sources.refused(str(there), f"{at.host} leads there without encryption")
    return there


def _check_closed(where: Place) -> None:
    if shut := sources.closed(where):
        raise CliError("LOGIN_REQUIRED", f"{where.key} refused a request (HTTP {shut[0]}) and is left alone for 24 hours", "leave it, and tell the user", retry_after_sec=_seconds(shut[1]))


def _load_robots(at: Address) -> None:
    """Asks for robots.txt and keeps what it says. Its redirects obey questions 1 and 2 too; one that leads nowhere is no answer."""
    status, rules = None, {}
    target = Address(at.scheme, at.host, "/robots.txt")
    for hop in range(robots.REDIRECTS + 1):
        try:
            where = sources.place(target)
            if hop:
                _check_closed(where)
            r = _ask(where, target, 2, accept="text/plain, */*;q=0.5", limit=robots.SIZE, seconds=60, cut=True)
        except CliError as e:
            if isinstance(e, NoAnswer) or hop and e.code in ("URL_REFUSED", "LOGIN_REQUIRED"):
                break
            raise
        try:
            there = _next(target, r)
        except CliError:
            break
        if there is None:
            status = r.status_code
            rules = robots.read(r.content) if robots.usable(status) else {}
            break
        target = there
    sources.keep_robots(at.origin, status, rules)


def _check_robots(at: Address) -> None:
    """Question 3."""
    kept = sources.kept_robots(at.origin)
    if kept is None:
        _load_robots(at)
        kept = sources.kept_robots(at.origin)
    if kept is None:  # the clock was set back in between
        raise CliError("RATE_LIMITED", f"the robots.txt of {at.origin} could not be kept", "retry later", retry_after_sec=60)
    status, rules, left = kept
    if robots.usable(status) is None:
        raise CliError("RATE_LIMITED", f"the robots.txt of {at.origin} gave no answer that counts" + (f" (HTTP {status})" if status else "") + ", so nothing is read there",
                       "go on with something else until then", retry_after_sec=_seconds(left))
    if name := robots.closed_for(rules, at.path):
        raise sources.refused(str(at), "its robots.txt closes this path " + ("for every program" if name == "*" else f"for `{name}`"))


def allowed(at: Address, source: str | None = None) -> Place:
    """Questions 1 to 3."""
    where = sources.place(at, source)
    _check_closed(where)
    _check_robots(at)
    return where


# --- only what is new -------------------------------------------------------------------------------------

def _values(r: httpx.Response) -> tuple[str, str]:
    """`ETag` and `Last-Modified` of an answer, "" for one that cannot go back. A date says something only when it was over before the answer: a page
    can change twice in a second, and a clock that is ahead would hide every change until then."""
    etag, modified = r.headers.get("etag", ""), r.headers.get("last-modified", "")
    if not re.fullmatch(r"[\x21-\x7e](?:[\x20-\x7e]{0,198}[\x21-\x7e])?", etag, re.A):
        etag = ""
    try:
        if not re.fullmatch(r"[A-Z][a-z]{2}, \d\d [A-Z][a-z]{2} \d{4} \d\d:\d\d:\d\d GMT", modified, re.A) or \
                (parsedate_to_datetime(r.headers.get("date", "")) - parsedate_to_datetime(modified)).total_seconds() < 60:
            modified = ""
    except (ValueError, TypeError):  # no date
        modified = ""
    return etag, modified


def _mark(values: tuple[str, str]) -> str:
    """What a reader keeps of the two values: enough to know them again, and nothing that could become a header."""
    return hashlib.sha256("\0".join(values).encode()).hexdigest()[:16] if any(values) else ""


# --- what the readers call --------------------------------------------------------------------------------

def get(source: str | None, url: str, *, params: dict[str, Any] | None = None, accept: str = ACCEPT, retries: int = 2, limit: int = 20 * MB, seconds: float = 120,
        into: IO[bytes] | None = None, look: Callable[[httpx.Response], object] | None = None, mark: str | None = None) -> httpx.Response:
    """A page, a feed, a file. `source` names the entry that is meant, for the first address; None: the one that the address belongs to. With `into`
    the body goes to that file.

    `mark` is for a reader that wants only what is new: "" at first, later the mark of the answer whose content it has stored. The answer has status 304
    when nothing changed since then, else its own mark in `extensions["mark"]`. A mark that does not fit the kept values does nothing: the page comes."""
    if params:
        url = str(httpx.URL(url).copy_merge_params({k: v for k, v in params.items() if v is not None}))
    at = sources.address(url)
    for hop in range(REDIRECTS + 1):
        where = allowed(at, source if hop == 0 else None)
        given = sources.given(at) if mark and hop == 0 else None
        if given and _mark(given) != mark:
            given = None
        r = _ask(where, at, retries, accept=accept, limit=limit, seconds=seconds, into=into, look=look, given=given)
        if given and r.status_code == 304:
            return r
        there = _next(at, r)
        if there is None:
            _raise_for_status(r, where)
            if mark is not None and hop == 0:
                values = _values(r)
                sources.keep_given(at, *values)
                r.extensions["mark"] = _mark(values)
            return r
        at = there
    raise sources.refused(url, f"it leads on more than {REDIRECTS} times")


def _raise_for_status(r: httpx.Response, where: Place) -> None:
    code = r.status_code
    if 200 <= code < 300:
        return
    if code in (401, 403, 451):
        sources.close(where, code)
        raise CliError("LOGIN_REQUIRED", f"{where.key} refused the request (HTTP {code}) and is left alone for 24 hours", "the site does not show this to fsh: leave it, and tell the user", retry_after_sec=86400)
    if code == 429:
        ra = r.headers.get("Retry-After", "")
        raise CliError("RATE_LIMITED", f"{where.key} rate limit (HTTP 429)", "wait before retrying", retry_after_sec=int(ra) if ra.isdigit() else 120)
    if code == 404:
        raise CliError("NOT_FOUND", f"{r.request.url} not found (HTTP 404)")
    if code == 410:
        raise CliError("GONE", f"{r.request.url} is gone (HTTP 410)")
    raise CliError("RATE_LIMITED", f"{where.key} answered HTTP {code}", "retry later", retry_after_sec=300)


def get_json(source: str | None, url: str, **how: Any) -> Any:
    r = get(source, url, **how)
    try:
        return r.json()
    except ValueError:
        raise CliError("UNSUPPORTED", f"{url[:200]} did not answer with JSON") from None


def get_text(source: str | None, url: str, **how: Any) -> str:
    return get(source, url, **how).text
