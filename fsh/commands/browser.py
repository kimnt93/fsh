"""`fsh browser …`: the Firefox that fsh loads for itself, and what it needs on this computer.

It answers in a process of its own, never in the helper process: no other command waits for the browser (DMN-R5)."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core import config, sites
from fsh.core.home import old_browser_profile
from fsh.core.output import CliError, Result
from fsh.core.sites import Site

WHAT_IT_IS = "Firefox {version} from cdn.playwright.dev, and FFmpeg, which Playwright always brings along and fsh never uses: about 110 MB to load, 330 MB on the disk, in {folder}. It needs no admin rights, touches no browser of yours and reads nothing by itself."


def old_places() -> list[dict[str, str]]:
    """What earlier ways of logging in left here: the places only, nothing is opened."""
    home, here = config.data_dir(), sites.browser_folder()
    places = [
        (here / "Default", "the Chrome profile of the earlier version, in which you logged in through a window; it may hold logins. `fsh site logout --all` deletes it, and every imported login too"),
        (old_browser_profile(), "the browser profile of a still earlier version; it may hold a login"),
        (home / "sessions", "the sessions that were sent here from another computer; they may hold cookies"),
        (Path(os.getenv("AGE_IDENTITY_FILE") or "~/.config/finsocnet/age_identity.txt").expanduser(), "the key that opens such session bundles"),
        (Path("~/.config/finsocnet/remote.toml").expanduser(), "the address the session export was sent to"),
        (Path("~/.local/share/finsocnet/bundles").expanduser(), "the session bundles that were made on this computer"),
    ]
    return [{"path": str(p), "what": what} for p, what in places if os.path.lexists(p)]


def trial() -> str:
    """Starts Firefox once in an empty folder, with its filter and its guard, and ends it. No page opens."""
    from fsh.browser import firefox
    with tempfile.TemporaryDirectory(prefix="fsh-doctor-") as folder:
        try:
            firefox.start(Path(folder) / "browser", Site("doctor", ("fsh.invalid",), 0)).close()
        except CliError as e:
            return e.message
    return ""


def folder_state() -> dict[str, Any]:
    path = sites.browser_folder()
    why = sites.unsafe_place(path, config.data_dir())
    if why is None and os.path.lexists(path):
        why = sites.unsafe_folder(os.lstat(path), os.geteuid())
    return {"path": str(path), "exists": os.path.lexists(path), "safe": why is None, **({"problem": why} if why else {})}


def doctor() -> Result:
    from fsh.browser import firefox
    built, folder, old = firefox.build(), folder_state(), old_places()
    warnings = [f"{o['path']}: {o['what']}. fsh does not use it any more and deletes nothing by itself" for o in old]
    if not folder["safe"]:
        warnings.append(f"{folder['path']}: {folder['problem']}. fsh opens no browser there until you have corrected it")
    state: dict[str, Any] = {"browser": f"Firefox {built.version}", "works": False}
    try:
        firefox.installed()
    except CliError as e:
        if e.code != "BROWSER_MISSING":
            raise
        return Result({"ready": False, **state, "what_you_can_do": e.hint, "libraries_missing": [], "folder": folder, "old": old}, [e.message, *warnings])
    libraries = firefox.missing_libraries()
    if libraries:
        warnings.append(f"libraries of the system are missing: {', '.join(libraries)}. Installing them is the only step that needs admin rights: your package manager finds the packages by these names")
    problem = "" if libraries else trial()
    if problem:
        warnings.append(problem)
    if (day := firefox.built_on()) and (age := (date.today() - day).days) > firefox.OLD_AFTER:
        warnings.append(f"this Firefox is {age} days old, and security fixes come only with a newer one: update fsh, then type `{firefox.INSTALL}`")
    works = not libraries and not problem
    return Result({"ready": works and folder["safe"], **state, "works": works, "built_on": day.isoformat() if day else None, "libraries_missing": libraries, "folder": folder, "old": old}, warnings)


def offer() -> None:
    """Before the first site: loads the browser after a yes in the terminal. Without it nothing goes on."""
    from fsh.browser import firefox
    try:
        firefox.installed()
        return
    except CliError as e:
        if e.code != "BROWSER_MISSING":
            raise
    install(False)


def install(yes: bool) -> Result:
    from fsh.browser import firefox
    try:
        return Result({"browser": f"Firefox {firefox.build().version}", "path": str(firefox.installed()), "loaded": False})
    except CliError as e:
        if e.code != "BROWSER_MISSING":
            raise
    if not yes:
        if not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
            raise CliError("USAGE", "the browser is loaded only after a yes", f"type `{firefox.INSTALL}` in a terminal, or add --yes")
        print(f"\nfsh needs a browser of its own: {WHAT_IT_IS.format(version=firefox.build().version, folder=firefox.build_folder())}\n")
        try:
            answer = input("Load it now? Type yes: ")
        except (EOFError, KeyboardInterrupt):
            print()
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            raise CliError("BROWSER_MISSING", "the browser was not loaded", f"type `{firefox.INSTALL}` when you want it")
    path = firefox.install()
    libraries = firefox.missing_libraries()
    return Result({"browser": f"Firefox {firefox.build().version}", "path": str(path), "loaded": True}, [f"libraries of the system are missing: {', '.join(libraries)}"] if libraries else [])


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh browser", description="The browser of fsh: a Firefox of its own, without a window. It reads only what you have turned on, and it changes nothing there.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    i = sub.add_parser("install", help="load the Firefox of fsh once, after a yes; no admin rights")
    i.add_argument("--yes", action="store_true", help="do not ask")
    d = sub.add_parser("doctor", help="start the browser once in an empty folder and say what is missing; changes nothing")
    for c in (i, d):
        c.add_argument("--format", choices=["json", "text"], default="json")
    _run("browser", p, list(sys.argv[1:] if argv is None else argv), lambda args: doctor() if args.cmd == "doctor" else install(args.yes))
