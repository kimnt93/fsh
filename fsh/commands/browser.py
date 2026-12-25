"""`fsh browser …`: what the browser needs on this computer, and the window in which the user logs in.

It answers in a process of its own, never in the helper process: no other command waits for the browser."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core import config
from fsh.core.home import old_browser_profile
from fsh.core.output import CliError, Result

WHAT_TO_DO = {
    "browser": "install Google Chrome from its own package: scripts/setup_browser.sh shows the steps, and only the owner of this computer runs them",
    "sandbox": "use a Chrome installed from its own package: the system gives a downloaded one no sandbox. fsh never starts Chrome without it",
    "screen": "install Xvfb, a screen without a monitor: scripts/setup_browser.sh shows the step, and only the owner of this computer runs it",
}


def old_places() -> list[dict[str, str]]:
    """What the earlier way of logging in left here: the places only, nothing is opened."""
    home = config.data_dir()
    places = [
        (old_browser_profile(), "the browser profile of the earlier version; it may hold a login"),
        (home / "sessions", "the sessions that were sent here from another computer; they may hold cookies"),
        (Path(os.getenv("AGE_IDENTITY_FILE") or "~/.config/finsocnet/age_identity.txt").expanduser(), "the key that opens such session bundles"),
        (Path("~/.config/finsocnet/remote.toml").expanduser(), "the address the session export was sent to"),
        (Path("~/.local/share/finsocnet/bundles").expanduser(), "the session bundles that were made on this computer"),
    ]
    return [{"path": str(p), "what": what} for p, what in places if os.path.lexists(p)]


def trial() -> tuple[dict[str, str], list[dict[str, str]]]:
    """Starts Chrome once with an empty profile and closes it. The state of each part, and what is missing."""
    from fsh.browser import chrome, window
    program = chrome.find()
    own_screen, xvfb = os.environ.get("DISPLAY"), shutil.which("Xvfb")
    state = {"browser": f"{program.name}, {program.path}" if program else "missing",
             "sandbox": "not tried: it needs the browser",
             "screen": "a virtual one (Xvfb)" if xvfb else "the one of this session" if own_screen else "missing"}
    if program and (xvfb or own_screen):
        with tempfile.TemporaryDirectory(prefix="fsh-doctor-") as folder:
            try:
                with window.virtual_screen(Path(folder)) if xvfb else nullcontext(own_screen) as screen:
                    chrome.start(Path(folder) / "profile", str(screen) if not xvfb else screen).close()
                state["sandbox"] = "on"
            except CliError as e:
                part = (e.details or [{"path": "browser"}])[0]["path"]
                state["sandbox"] = "not tried: Chrome did not run"
                state[part] = f"does not work: {e.message}"
    elif program:
        state["sandbox"] = "not tried: it needs a screen"
    missing = [{"part": part, "state": state[part], "what_you_can_do": WHAT_TO_DO[part]} for part in WHAT_TO_DO if state[part] == "missing" or state[part].startswith("does not work")]
    return state, missing


def profile_state() -> dict[str, Any]:
    from fsh.browser import chrome
    path = chrome.profile_folder()
    why = chrome.unsafe_place(path, config.data_dir())
    if why is None and os.path.lexists(path):
        why = chrome.unsafe_folder(os.lstat(path), os.geteuid())
    users = chrome.Profile(path.resolve()).browsers() if path.is_dir() else []
    return {"path": str(path), "exists": os.path.lexists(path), "safe": why is None, **({"problem": why} if why else {}),
            "in_use_by": None if not users else "agent" if all(u.agent for u in users) else "user"}


def doctor() -> Result:
    if not sys.platform.startswith("linux"):
        raise CliError("UNSUPPORTED", "the browser of fsh runs on Linux only")
    state, missing = trial()
    profile, old = profile_state(), old_places()
    warnings = [f"{o['path']}: {o['what']}. fsh does not use it any more and deletes nothing; delete it yourself when you do not need it" for o in old]
    if not profile["safe"]:
        warnings.append(f"{profile['path']}: {profile['problem']}. fsh opens no browser there until you have corrected it")
    return Result({"ready": not missing and profile["safe"], **state, "missing": missing, "profile": profile, "old": old,
                   "view": "ready" if shutil.which("x11vnc") and shutil.which("Xvfb") else "not possible: `fsh browser login --view` needs x11vnc and Xvfb"}, warnings)


def login(args: argparse.Namespace) -> Result:
    if not sys.stdin.isatty():
        raise CliError("USAGE", "only the user opens the login window, in a terminal", "ask the user to type this command")
    from fsh.browser import chrome, window
    try:
        window.user_window(chrome.profile_folder(), args.address, args.view)
    except KeyboardInterrupt:
        return Result({"closed": False}, ["the login window stays open, and the agent has no browser until you close it; close it in the window itself"])
    return Result({"closed": True})


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh browser", description="The browser of fsh: a real Chrome in which only you log in.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    d = sub.add_parser("doctor", help="start Chrome once with an empty profile and say what is missing; changes nothing")
    w = sub.add_parser("login", help="open the window in which you log in; only you close it")
    w.add_argument("address", nargs="*", help="pages to open, such as https://example.com/login")
    w.add_argument("--view", action="store_true", help="on a server: show the window at 127.0.0.1 to a VNC viewer, with a password for one login")
    for c in (d, w):
        c.add_argument("--format", choices=["json", "text"], default="json")
    _run("browser", p, list(sys.argv[1:] if argv is None else argv), lambda args: doctor() if args.cmd == "doctor" else login(args))
