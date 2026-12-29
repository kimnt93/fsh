"""`fsh site …`: the sites with a warning, the switch that only the user turns on, and the login that only the user brings.

`list`, `steps`, `warning`, `off` and `learn` are for everybody; `learn` needs a site that is on, like every reading. The others are for the user alone: standard input and output must be a terminal that no agent
program has opened, and the user types the name of the site. No option, setting or file takes the place of that (SIT-R1, IMP-R2). A program can imitate
a terminal; ADR-007 says what that means. The group answers in a process of its own, never in the helper process."""

from __future__ import annotations

import argparse
import os
import signal
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from fsh.commands import browser
from fsh.commands._script import _Parser, _run
from fsh.core import sites, sources
from fsh.core.db import has, transaction
from fsh.core.output import CliError, Result
from fsh.core.sites import Site

if TYPE_CHECKING:
    from fsh.browser import reader
    from fsh.core.cookies import Choice


# --- for everybody ----------------------------------------------------------------------------------------

def _shown(db: Any, site: Site, login: str) -> dict[str, Any]:
    now, why = sites.state(sites._row(db, site.name), site)
    known = sites.login(db, site)
    ends = {} if known is None else {"login_ends": None, "why": f"its login has ended: {sites.import_hint(site)}"} if known.over(sites._now()) else {"login_ends": sites.day_of(known.until)}
    return {"site": site.name, "state": now, **({"why": why} if why else {}), "hosts": list(site.hosts), "login": login, **({k: v for k, v in ends.items() if k != "why" or not why}), "steps_used": sites.used(db, site), "steps_limit": site.steps, **_layout(site.name)}


def _layout(name: str) -> dict[str, Any]:
    """Do its marks fit? Nothing for a site that is read by the general rule for every page."""
    from fsh.browser import steps
    try:
        now = steps.of(name)
    except CliError as e:
        return {"layout": {"state": "broken", "why": e.message}}
    return {"layout": dict(steps.shown(now))} if now else {}


def show_list() -> Result:
    """Writes nothing. A file that cannot be read lets nothing through, so every site is shown as off."""
    warnings = []
    entries = sources.entries()
    try:
        with sites.opened(make=False) as db:
            added = {r["host"]: r["host"] for r in db.execute("SELECT host FROM added ORDER BY host")} if db else {}
            rows = [_shown(db, s, entries[s.name].login if s.name in entries else "if asked") for s in sites.every(added)]
    except CliError as e:
        warnings.append(f"every site counts as off: {e.message}")
        rows = [_shown(None, s, entries[s.name].login) for s in sites.every({})]
    return Result({"sites": rows, "open": [{"source": e.name, "hosts": list(e.all_hosts), "seconds_between": e.fast.min_gap_ms / 1000, "per_day": e.fast.per_day, **({"per_hour": e.fast.per_hour} if e.fast.per_hour else {}), **_layout(e.name)}
                                           for e in entries.values() if e.fast]}, warnings)


def _site(name: str) -> Site:
    return sites.find(name, {} if name in sources.entries() else sites.added_hosts())


def show_steps(name: str) -> Result:
    """The addresses of stopped requests come from the page, so only a person sees them; an agent gets their number."""
    from fsh.core.caller import caller
    site = _site(name)
    with sites.opened(make=False) as db:
        now, why = sites.state(sites._row(db, name), site)
        stopped = sites.stopped_requests(db, site)
        allowed = [{"method": r.method, "address": r.address, "operation": f"{r.field}={r.is_}".replace("\\", "") if r.field else ""} for r in (*site.reads, *sites.allowed_reads(db, site))]
        return Result({"site": name, "state": now, **({"why": why} if why else {}), "steps_used": sites.used(db, site), "steps_limit": site.steps, "seconds_between": sites.GAP // 1000,
                       "allowed": allowed, "stopped": stopped if caller() == "person" else len(stopped),
                       **_marks(name),
                       "how_to_read": f"only {', '.join(site.open)}" if site.open else "every page on its hosts whose address neither acts nor is private"})


def _marks(name: str) -> dict[str, Any]:
    """For the user who asks why nothing is stored: by which marks the posts are read, and how often they did not fit since the last good read. Marks that
    were learned here come from a page, so only a person sees them."""
    from fsh.browser import steps
    from fsh.core.caller import caller
    now = steps.of(name)
    if now is None:
        return {}
    marks = {k.name: {"address": list(k.addresses), **k.marks(), "min": k.least} for k in now.kinds} if not now.learned or caller() == "person" else sorted(k.name for k in now.kinds)
    return {"layout": {**steps.shown(now), "failures_in_a_row": steps.failures(name), "marks": marks, "find": now.find or None}}


def learn(name: str, run: int | None) -> Result:
    """New marks from an agent that points at posts, in the locked session as it is. The caller gets numbers, a state and codes."""
    from fsh.agent import loop
    from fsh.browser import steps
    from fsh.commands import agent as sessions
    from fsh.core import drift
    from fsh.core.caller import caller
    site = _site(name)
    if steps.of(name) is None:
        raise CliError("UNSUPPORTED", f"{name} has no page of steps: its posts are read by the general rule for every page, and there is nothing to learn")
    conn = sessions._conn()

    def work(rid: int) -> dict[str, Any]:
        if has(conn, "learn_tries"):  # `fsh agent run` begins none of its own today
            with transaction(conn):
                drift.tries_to_learn(conn, name, rid)
        done = loop.learn(conn, site, agent, rid)
        return {**done, **({"marks": {k.name: k.marks() for k in now.kinds}} if caller() == "person" and (now := steps.of(name)) else {})}

    try:
        agent = loop.chosen()
        done = sessions._with_run(conn, f"learn the marks of {name}", agent.program, agent.model, run, work, ("fsh-read",))
    finally:
        conn.close()
    if done.data["outcome"] == "not enough":
        done.warnings.append(f"nothing has changed: `fsh site learn {name}` can be tried again")
    elif done.data["outcome"] == "learned":
        done.warnings.append(f"the new marks are a draft until a session has stored something by them: `fsh agent read {name} \"new posts\"`")
    return done


def to_learn() -> dict[str, str]:
    """The sites that are on and whose marks should be worked out again: `broken`, or `due` for their check."""
    from fsh.browser import steps
    with sites.opened(make=False) as db:
        on = [s.name for s in sites.every(sites.added_hosts()) if sites.state(sites._row(db, s.name), s)[0] == "on"] if db else []
    return {name: why for name in on if (why := steps.wants(name))}


def broken() -> list[dict[str, str]]:
    """The sites that are not off and by whose marks nothing is read any more, since when and why. A mark or an address is not among it."""
    from fsh.browser import steps
    with sites.opened(make=False) as db:
        there = [s.name for s in sites.every(sites.added_hosts()) if sites.state(sites._row(db, s.name), s)[0] != "off"] if db else []
    return [{"site": name, "since": steps.broken_since(name) or sites.day_of(sites._now()) or "", "what": now.why or "its marks cannot be read"}
            for name in there if steps.wants(name) == "broken" and (now := steps.of(name))]


def steps_in_use(name: str, number: int) -> bool:
    """Whether the posts of this site are read by this version of its marks now."""
    from fsh.browser import steps
    _site(name)
    now = steps.of(name)
    return now is not None and now.version == number and now.state != "broken"


def steps_taken_back(name: str, number: int) -> None:
    from fsh.browser import steps
    steps.taken_back(name, number)


def show_warning(name: str) -> Result:
    site = _site(name)
    return Result({"site": name, "warning": site.warning or f"{name} is an open source: it needs no switch"})


def off(name: str) -> Result:
    site = _own(name)
    with sites.opened(make=False) as there:
        if there is None:  # nothing was ever turned on, and nothing is written
            return Result({"site": name, "state": "off"})
    with sites.opened() as db:
        assert db
        sites.turn_off(db, site)
    return Result({"site": name, "state": "off"})


def _own(name: str) -> Site:
    site = _site(name)
    if not site.own:
        raise CliError("USAGE", f"{name} is an open source: it needs no switch and no login")
    return site


# --- for the user alone -----------------------------------------------------------------------------------

def person_only() -> None:
    """Comes back only for a person at a terminal of their own."""
    from fsh.core.caller import who
    kind, why = who()
    if not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()):
        kind, why = "agent", "this is no terminal"
    if kind != "person":
        raise CliError("USAGE", f"only the user does this, in a terminal, and types the name: {why}", "ask the user to type this command in a terminal of their own")


def typed(name: str, before: str) -> None:
    """Comes back only when the user has typed this name in a terminal."""
    person_only()
    print(f"\n{before}\n")
    try:
        answer = input(f"Type {name} to go on, anything else to leave it: ")
    except (EOFError, KeyboardInterrupt):
        print()
        answer = ""
    if answer.strip() != name:
        raise CliError("USAGE", "the name was not typed: nothing has changed")


def on(name: str) -> Result:
    site = _own(name)
    typed(name, site.warning)
    with sites.opened() as db:
        assert db
        sites.turn_on(db, site)
        now, why = sites.state(sites._row(db, name), site)
    warnings = [f"it stays stopped until you type `fsh site resume {name}`"] if now == "stopped" else []
    if site.login == "needed":
        warnings.append(f"it shows nothing without a login: `fsh site import {name} cookies.txt` brings yours")
    try:
        browser.offer()
    except CliError as e:
        warnings.append(f"{e.message}: {e.hint}")
    return Result({"site": name, "state": now, **({"why": why} if why else {})}, warnings)


def resume(name: str) -> Result:
    site = _site(name)
    with sites.opened(make=False) as db:
        now, why = sites.state(sites._row(db, name), site)
        row = sites._row(db, name)
        if row is None or row["stopped"] is None:
            raise CliError("USAGE", f"{name} is not stopped")
    typed(name, f"{name} was stopped: {row['reason']}\nLook into the site first, in your own browser, and leave it alone when it still wants a check.")
    with sites.opened() as db:
        assert db
        sites.resume(db, site)
        now, why = sites.state(sites._row(db, name), site)
    return Result({"site": name, "state": now, **({"why": why} if why else {})})


# --- the login that the user brings -----------------------------------------------------------------------

REACH = "Old bytes on the disk, the clipboard and copies that another program keeps in step are beyond fsh"


class Export:
    """The file of the user. It is held open from the first look to the last, so that what is deleted is what was read."""

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self._fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as e:
            raise CliError("USAGE", "this file cannot be read: " + ("it is a link" if path.is_symlink() else e.strerror or "it is missing"), "give the file itself, as the browser has saved it") from None
        self._was = os.fstat(self._fd)
        why = "it is not a file" if not stat.S_ISREG(self._was.st_mode) else "it belongs to another user" if self._was.st_uid != os.geteuid() else ""
        if why:
            os.close(self._fd)
            raise CliError("USAGE", f"this file cannot be read: {why}", "give the file itself, as the browser has saved it")

    def read(self) -> bytes:
        from fsh.core import cookies
        with os.fdopen(os.dup(self._fd), "rb") as f:
            return f.read(cookies.SIZE + 1)

    def delete(self) -> str:
        """Deletes the file when it is still the one that was read. Why not, or ""."""
        def same(a: os.stat_result) -> bool:
            return all(getattr(a, k) == getattr(self._was, k) for k in ("st_dev", "st_ino", "st_size", "st_mtime_ns"))
        try:
            if not same(os.lstat(self.path)):
                return "it has changed since it was read"
            os.unlink(self.path)
        except OSError as e:
            return e.strerror or "the system does not allow it"
        return "it has another name on this disk: delete that one yourself" if self._was.st_nlink > 1 else ""

    def close(self) -> None:
        os.close(self._fd)


class _Ended(KeyboardInterrupt):
    """The terminal was closed, or somebody has ended this command."""


@contextmanager
def _orderly() -> Iterator[None]:
    """A closed terminal and a kill let this command put things back, as Ctrl-C does."""
    def end(number: int, frame: Any) -> None:
        raise _Ended
    before = {s: signal.signal(s, end) for s in (signal.SIGHUP, signal.SIGTERM)}
    try:
        yield
    finally:
        for s, old in before.items():
            signal.signal(s, old)


def paste() -> bytes:
    """What the user pastes, without a sign of it on the screen. The terminal gives its keys one by one meanwhile: in its usual way it cuts a line after
    4,096 bytes. It ends with the closing mark that a terminal sets behind a paste, or with Ctrl-D."""
    import termios
    import tty

    from fsh.core import cookies
    fd = sys.stdin.fileno()
    was, got = termios.tcgetattr(fd), bytearray()
    try:
        tty.setraw(fd, termios.TCSAFLUSH)  # from here on nothing is shown
        os.write(sys.stdout.fileno(), b"Paste the export now. Nothing of it is shown. Ctrl-D ends it, Ctrl-C leaves it.\r\n\x1b[?2004h")
        while True:
            part = os.read(fd, 65536)
            if not part:
                raise _Ended
            got += part
            opened = got.find(b"\x1b[200~")
            if opened >= 0:
                if (closed := got.find(b"\x1b[201~", opened)) >= 0:
                    return bytes(got[opened + 6:closed])
            elif b"\x03" in part:
                raise KeyboardInterrupt
            elif (closed := got.find(b"\x04")) >= 0:
                return bytes(got[:closed])
            if opened >= 0 and part == b"\x03":  # the closing mark never came
                raise KeyboardInterrupt
            if len(got) > cookies.SIZE:
                raise CliError("VALIDATION_ERROR", "the paste is too large", cookies.HOW)
    except OSError:  # the terminal is gone
        raise _Ended from None
    finally:
        try:
            os.write(sys.stdout.fileno(), b"\x1b[?2004l")
            termios.tcsetattr(fd, termios.TCSAFLUSH, was)
        except (OSError, termios.error):
            pass


def import_(name: str, file: str | None) -> Result:
    site = _own(name)
    if site.login == "none":
        raise CliError("USAGE", f"fsh reads {name} without a login", f"type `fsh site on {name}`")
    person_only()
    with sites.opened(make=False) as db:
        now, why = sites.state(sites._row(db, name), site)
    if now == "stopped":
        raise CliError("SITE_STOPPED", f"{name} is stopped: {why}. An import does not lift this", f"type `fsh site resume {name}` first")
    export = Export(Path(file).expanduser()) if file else None
    try:
        what = f"fsh reads the file, keeps the cookies of {', '.join(site.hosts)} in a browser of its own on this computer, opens the front page once, and deletes the file when the site accepts the login." if export else \
            f"You then paste the export. fsh keeps the cookies of {', '.join(site.hosts)} in a browser of its own on this computer and opens the front page once. The paste is written nowhere."
        typed(name, f"{site.warning}\n\n{what} {REACH}. This also turns {name} on.")
        try:
            with _orderly():
                browser.offer()
                account = input("Your account name there; fsh cuts it out of everything that it reads (Enter: none): ").strip()
                done = _bring(site, export.read() if export else paste(), account[:100])
        except KeyboardInterrupt:
            raise CliError("USAGE", "it was left: nothing has changed", "the file is still there" if export else None) from None
        except CliError as e:
            raise CliError(e.code, e.message, "; ".join(filter(None, (e.hint, "nothing of a login has changed" + (", and the file is still there: delete it when you do not need it" if export else "")))), e.retry_after_sec) from None
        kept = export.delete() if export else ""
    finally:
        if export:
            export.close()
    warnings = [f"{REACH}: delete them yourself."]
    if export and kept:
        warnings.insert(0, f"the file is still there, delete it yourself: {kept}")
    if not site.session:
        warnings.append(f"nobody has told fsh which cookies are the login of {name}: it took the front page, which asked for none, as the sign of it")
    return Result({"site": name, "state": "on", "signed_in": True, **done, **({"file_deleted": not kept or "another name" in kept} if export else {})}, warnings)


def _refused(site: Site, bad: reader.Trouble) -> CliError:
    if bad.code == "SITE_STOPPED":
        return CliError("SITE_STOPPED", f"{site.name}: {bad.why}", f"look into the site in your own browser; `fsh site resume {site.name}` ends the stop")
    return CliError("LOGIN_REQUIRED", f"{site.name} does not accept this login: {bad.why}", "log in there again in a private window, export, and close the window without logging out")


def _bring(site: Site, data: bytes, account: str) -> dict[str, Any]:
    """IMP-R4: looks first and stores later. The new login gets a folder of its own beside the older one, and takes its place only after the site has
    accepted it."""
    from fsh.browser import firefox, reader
    from fsh.core import cookies
    with firefox.held(site) as place, sites.opened() as db:
        assert db
        choice: Choice = cookies.choose(cookies.read(data), site, sites.clock())
        was, _ = sites.state(sites._row(db, site.name), site)
        old = sites.login(db, site)
        sites.free_page(db, site)
        if was == "off":
            sites.turn_on(db, site)
        try:
            running = firefox.start(place.new, site)
            try:
                stored = reader.put_in(running, choice.taken)
                sites.keep_login(db, site, choice.until, account)
                sites.step(db, site, 0, "open")
                bad = reader.signed_in(running, site)
                end = reader.keep(running, site) if bad is None else None
            finally:
                running.close()
                sites.free_page(db, site)
            if bad or end is None:
                raise _refused(site, bad or reader.Trouble("LOGIN_REQUIRED", "the site has taken the login away again"))
            place.swap()
            sites.keep_login(db, site, end, account)
        except BaseException as e:
            with firefox.undisturbed():
                sites.put_back(db, site, old)
                if was == "off":
                    sites.turn_off(db, site)
                if isinstance(e, CliError) and e.code == "SITE_STOPPED":  # SIT-R5: a stop sign counts here, too
                    sites.stop(db, site, e.message.partition(": ")[2])
            raise
    return {"cookies_taken": stored, "of_other_sites_left_out": choice.left_out, "ended_already": choice.ended, "refused_by_the_browser": len(choice.taken) - stored, "login_ends": sites.day_of(int(end * 1000))}


def logout(name: str) -> Result:
    from fsh.browser import firefox
    site = _own(name)
    typed(name, f"fsh deletes its browser folder of {name} with the login in it. The site itself is not told: end the session there yourself, if you want that. The switch stays as it is.")
    gone = firefox.forget(site)
    with sites.opened() as db:
        assert db
        sites.drop_login(db, site)
    return Result({"site": name, "deleted": gone}, ["the site was not told: it can still keep this login on its side"])


def logout_all() -> Result:
    from fsh.browser import firefox
    typed("all", "This deletes the browser folders of every site with every login in them, and the Chrome profile of the earlier version when it is still there. The switches and the counts of the sites stay. The sites themselves are not told.")
    firefox.forget_all()
    with sites.opened() as db:
        assert db
        sites.drop_login(db, None)
    return Result({"deleted": str(sites.browser_folder())}, ["the sites were not told: they can still keep these logins on their side"])


def allow(name: str, method: str, address: str, operation: str) -> Result:
    site = _own(name)
    typed(name, f"From now on a page of {name} may load a list with this request:\n{method} {address} {operation}\n" + ("" if operation else "Without an operation every request to this address goes out, also one that changes something.\n")
          + f"fsh never allows one with these words in it: {', '.join(sites.NEVER_LISTS)}.")
    with sites.opened() as db:
        assert db
        read = sites.allow(db, site, method, address, operation)
    from fsh.browser import steps
    steps.again(name)  # its pages show more than before, so marks that did not fit get another try
    return Result({"site": name, "allowed": {"method": read.method, "address": read.address, "operation": operation}})


def add(address: str) -> Result:
    host = sites.name_of(address)
    typed(host, f"You add {host} as a site with a warning. Nobody has read its terms. fsh will only read there, with GET requests and at most {sites.STRICT} steps in 24 hours, and "
          f"nothing goes there before you have typed `fsh site on {host}`.")
    with sites.opened() as db:
        assert db
        site = sites.add(db, address)
    return Result({"site": site.name, "state": "off"}, [f"it is off: `fsh site on {site.name}` turns it on"])


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh site", description="The sites with a warning. They are off until you turn them on, in a terminal.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    say = {"list": "every site: on, off or stopped, its hosts and the steps it has left; and the open sources", "steps": "how many steps of 24 hours are used, how the site is read, and which requests of its pages were stopped",
           "warning": "what the site says about programs, what can happen to your account, and the limits", "off": "turn a site off; anybody can", "learn": "work out by which marks the posts of a site are found, when its layout has changed: an agent program points at posts, and nothing is stored",
           "on": "only you: shows the warning and wants the name of the site", "import": "only you: bring your login from a cookies.txt or a paste, and turn the site on", "logout": "only you: delete the login of the site on this computer",
           "resume": "only you: go on after a stop", "allow": "only you: one more list that a page may load, as `fsh site steps` shows it", "add": "only you: another site, with a warning that nobody has read its terms"}
    for cmd, text in say.items():
        c = sub.add_parser(cmd, help=text)
        if cmd == "add":
            c.add_argument("address", help="such as https://example.com/")
        elif cmd != "list":
            c.add_argument("site", nargs="?" if cmd == "logout" else None, help="its name, as `fsh site list` shows it")
        if cmd == "import":
            c.add_argument("file", nargs="?", help="the export: Netscape `cookies.txt` or a JSON list. Without it you paste")
        if cmd == "allow":
            c.add_argument("method", help="POST")
            c.add_argument("address")
            c.add_argument("operation", nargs="?", default="", help="such as operationName=HomeQuery")
        if cmd == "learn":
            c.add_argument("--run", type=int, help="work under this run; without it the session gets one of its own")
        if cmd == "logout":
            c.add_argument("--all", action="store_true", help="delete every login, and the browser profile of the earlier version")
        c.add_argument("--format", choices=["json", "text"], default="json")

    def answer(a: argparse.Namespace) -> Result:
        if a.cmd == "logout" and bool(a.site) == a.all:
            raise CliError("USAGE", "give the name of a site, or --all")
        return {"list": show_list, "steps": lambda: show_steps(a.site), "warning": lambda: show_warning(a.site), "off": lambda: off(a.site), "learn": lambda: learn(a.site, a.run), "on": lambda: on(a.site), "import": lambda: import_(a.site, a.file),
                "logout": lambda: logout_all() if a.all else logout(a.site), "resume": lambda: resume(a.site), "allow": lambda: allow(a.site, a.method, a.address, a.operation), "add": lambda: add(a.address)}[a.cmd]()

    _run("site", p, list(sys.argv[1:] if argv is None else argv), answer)
