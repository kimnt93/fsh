"""`fsh site …`: the sites with a warning, and the switch that only the user turns on.

`list`, `steps`, `warning` and `off` are for everybody. The others are for the user alone: standard input and output must be a terminal, and the user
types the name of the site. No option, setting or file takes the place of that (SIT-R1). A program can imitate a terminal; ADR-007 says what that
means. The group answers in a process of its own, never in the helper process."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from contextlib import nullcontext
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core import sites, sources
from fsh.core.output import CliError, Result
from fsh.core.sites import Site


# --- for everybody ----------------------------------------------------------------------------------------

def _shown(db: Any, site: Site, login: str) -> dict[str, Any]:
    now, why = sites.state(sites._row(db, site.name), site)
    return {"site": site.name, "state": now, **({"why": why} if why else {}), "hosts": list(site.hosts), "login": login, "steps_used": sites.used(db, site), "steps_limit": site.steps}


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
    return Result({"sites": rows, "open": [{"source": e.name, "hosts": list(e.all_hosts), "seconds_between": e.fast.min_gap_ms / 1000, "per_day": e.fast.per_day, **({"per_hour": e.fast.per_hour} if e.fast.per_hour else {})}
                                           for e in entries.values() if e.fast]}, warnings)


def _site(name: str) -> Site:
    return sites.find(name, {} if name in sources.entries() else sites.added_hosts())


def show_steps(name: str) -> Result:
    site = _site(name)
    with sites.opened(make=False) as db:
        now, why = sites.state(sites._row(db, name), site)
        return Result({"site": name, "state": now, **({"why": why} if why else {}), "steps_used": sites.used(db, site), "steps_limit": site.steps, "seconds_between": sites.GAP // 1000,
                       "allowed": sites.allowed_addresses(db, site), "how_to_read": None}, ["fsh has no steps for reading this site yet"])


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

def typed(name: str, before: str) -> None:
    """Comes back only when the user has typed this name in a terminal."""
    if not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()):
        raise CliError("USAGE", "only the user does this, in a terminal, and types the name of the site", "ask the user to type this command")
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
    return Result({"site": name, "state": now, **({"why": why} if why else {})}, [f"it stays stopped until you type `fsh site resume {name}`"] if now == "stopped" else [])


def resume(name: str) -> Result:
    site = _site(name)
    with sites.opened(make=False) as db:
        now, why = sites.state(sites._row(db, name), site)
        row = sites._row(db, name)
        if row is None or row["stopped"] is None:
            raise CliError("USAGE", f"{name} is not stopped")
    typed(name, f"{name} was stopped: {row['reason']}\nLook into the site first with `fsh site login {name}`, and leave it alone when it still wants a check.")
    with sites.opened() as db:
        assert db
        sites.resume(db, site)
        now, why = sites.state(sites._row(db, name), site)
    return Result({"site": name, "state": now, **({"why": why} if why else {})})


def _window(site: Site, view: bool) -> bool:
    """The login window at the front page of the site, until the user has closed it. False: the user left it open."""
    from fsh.browser import chrome, window
    try:
        window.user_window(chrome.profile_folder(), [f"https://{site.hosts[0]}/"], view)
    except KeyboardInterrupt:
        return False
    return True


def login(name: str, view: bool) -> Result:
    site = _own(name)
    with sites.opened(make=False) as db:
        now, why = sites.state(sites._row(db, name), site)
    if now == "off":
        raise CliError("SITE_OFF", f"{name} is off" + (f": {why}" if why else ""), f"type `fsh site on {name}` in a terminal")
    typed(name, f"A window opens at https://{site.hosts[0]}/. Log in there yourself, with your own account, and close the window when you are done. fsh sees nothing of what you type.")
    if not _window(site, view):
        return Result({"site": name, "closed": False}, ["the login window stays open, and the agent has no browser until you close it; close it in the window itself"])
    return Result({"site": name, "closed": True, "state": now}, [f"it stays stopped until you type `fsh site resume {name}`"] if now == "stopped" else [])


OLD_BYTES = "old bytes of a login can stay in the history and the cache of the browser; `fsh site logout --all` deletes the whole profile"


def _screen() -> Any:
    """Where Chrome runs while it deletes: a screen that nobody sees, else the one of this session."""
    from fsh.browser import chrome, window
    own = os.environ.get("DISPLAY")
    return nullcontext(own) if own and not shutil.which("Xvfb") else window.virtual_screen(chrome.private_folder(chrome.profile_folder()))


def logout(name: str, view: bool) -> Result:
    from fsh.browser import chrome
    site = _own(name)
    with sites.opened(make=False) as db:
        now, _ = sites.state(sites._row(db, name), site)
    typed(name, (f"A window opens at https://{site.hosts[0]}/. Log out there first and close the window. Then fsh" if now != "off" else "The site is off, so its own log-out is not opened. fsh")
          + f" deletes the cookies and the storage of {name} on this computer.")
    if now != "off" and not _window(site, view):
        raise CliError("WITH_USER", "the window is still open: nothing was deleted", "close it, then type this command again")
    entry = sources.entries().get(name)
    with _screen() as screen:
        gone = chrome.forget(chrome.profile_folder(), entry.all_hosts if entry else site.hosts, screen)
    return Result({"site": name, "cookies_deleted": gone}, [OLD_BYTES, *([] if now != "off" else ["the site itself was not told: it can still keep the login on its side"])])


def logout_all() -> Result:
    from fsh.browser import chrome
    typed("all", "This deletes the browser profile of fsh with every login in it. The switches and the counts of the sites stay. The sites themselves are not told.")
    chrome.forget_all(chrome.profile_folder(), (sites.sites_file().name, sites.sites_file().name + "-journal"))
    return Result({"deleted": str(chrome.profile_folder())})


def allow(name: str, address: str) -> Result:
    site = _own(name)
    typed(name, f"From now on a page of {name} may load a list from this address:\n{address}\nfsh never allows an address with one of these words in it: {', '.join(sites.NEVER_LISTS)}.")
    with sites.opened() as db:
        assert db
        return Result({"site": name, "allowed": sites.allow(db, site, address)})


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
    say = {"list": "every site: on, off or stopped, its hosts and the steps it has left; and the open sources", "steps": "how many steps of 24 hours are used, and how the site is read",
           "warning": "what the site says about programs, what can happen to your account, and the limits", "off": "turn a site off; anybody can",
           "on": "only you: shows the warning and wants the name of the site", "login": "only you: opens the window in which you log in", "logout": "only you: log out, then fsh deletes the cookies and the storage of the site",
           "resume": "only you: go on after a stop", "allow": "only you: one more address from which a page may load a list", "add": "only you: another site, with a warning that nobody has read its terms"}
    for cmd, text in say.items():
        c = sub.add_parser(cmd, help=text)
        if cmd == "add":
            c.add_argument("address", help="such as https://example.com/")
        elif cmd != "list":
            c.add_argument("site", nargs="?" if cmd == "logout" else None, help="its name, as `fsh site list` shows it")
        if cmd == "allow":
            c.add_argument("address")
        if cmd in ("login", "logout"):
            c.add_argument("--view", action="store_true", help="on a server: show the window at 127.0.0.1 to a VNC viewer, with a password for one login")
        if cmd == "logout":
            c.add_argument("--all", action="store_true", help="delete the whole browser profile, with every login")
        c.add_argument("--format", choices=["json", "text"], default="json")

    def answer(a: argparse.Namespace) -> Result:
        if a.cmd == "logout" and bool(a.site) == a.all:
            raise CliError("USAGE", "give the name of a site, or --all")
        return {"list": show_list, "steps": lambda: show_steps(a.site), "warning": lambda: show_warning(a.site), "off": lambda: off(a.site), "on": lambda: on(a.site), "login": lambda: login(a.site, a.view),
                "logout": lambda: logout_all() if a.all else logout(a.site, a.view), "resume": lambda: resume(a.site), "allow": lambda: allow(a.site, a.address), "add": lambda: add(a.address)}[a.cmd]()

    _run("site", p, list(sys.argv[1:] if argv is None else argv), answer)
