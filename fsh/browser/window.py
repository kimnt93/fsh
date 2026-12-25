"""The window in which the user logs in, and the private screen it can stand on.

The window is a plain Chrome without a control channel: fsh sees nothing of what is typed. Only the user closes it. It belongs to no
terminal, and fsh never sends it a signal: a login was lost that way. So it goes on when fsh ends, on a private screen too."""

from __future__ import annotations

import os
import secrets
import select
import shutil
import socket
import string
import struct
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import urlsplit

from fsh.browser import chrome
from fsh.core.output import CliError

QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True, "cwd": "/"}
WRONG_TRIES = 3  # then the picture ends
PASSWORD_LENGTH = 8  # VNC looks at no more


# --- a screen of its own ----------------------------------------------------------------------------------

class Screen(str):
    """What `DISPLAY` says, with the file of the key that opens the screen (`XAUTHORITY`)."""

    access: str


COOKIE = b"MIT-MAGIC-COOKIE-1"


def _visit(number: str, key: bytes) -> socket.socket:
    """A connection to the screen. The server ends when its last visitor has gone (`-terminate`), so this one keeps it until Chrome is there."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(10)
    s.connect(f"/tmp/.X11-unix/X{number}")
    s.sendall(struct.pack("<BxHHHHxx", ord("l"), 11, 0, len(COOKIE), len(key)) + COOKIE + b"\0" * (-len(COOKIE) % 4) + key)
    if s.recv(1) != b"\x01":
        s.close()
        raise CliError("BROWSER_UNAVAILABLE", "the private screen refused its own key")
    return s


@contextmanager
def virtual_screen(folder: Path) -> Iterator[Screen]:
    """A screen without a monitor (Xvfb) that only the holder of its key can open; the key lies in `folder`. It ends by itself when the last
    program on it has ended, also when fsh is gone by then."""
    program = shutil.which("Xvfb")
    if program is None:
        raise CliError("BROWSER_UNAVAILABLE", "there is no screen, and Xvfb, which makes one, is not installed", chrome.OWNER_CAN, details=[{"path": "screen", "problem": "Xvfb is not installed"}])
    key = secrets.token_bytes(16)
    fd, access = tempfile.mkstemp(prefix="fsh-screen-", dir=folder)  # mode 0600
    with os.fdopen(fd, "wb") as f:  # any host, any screen number
        f.write(struct.pack(">HHHH", 0xFFFF, 0, 0, len(COOKIE)) + COOKIE + struct.pack(">H", len(key)) + key)
    ready, tell = os.pipe()
    server = subprocess.Popen([program, "-displayfd", str(tell), "-screen", "0", f"{chrome.WINDOW[0]}x{chrome.WINDOW[1]}x24", "-nolisten", "tcp", "-auth", access, "-terminate"],
                              env={k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}, pass_fds=(tell,), **QUIET)
    os.close(tell)
    visit = None
    try:
        number = os.read(ready, 20).decode().strip() if select.select([ready], [], [], 20)[0] else ""
        if not number.isdigit():
            raise CliError("BROWSER_UNAVAILABLE", "Xvfb did not start", "look whether /tmp/.X11-unix exists and is writable", details=[{"path": "screen", "problem": "Xvfb did not start"}])
        visit = _visit(number, key)
        screen = Screen(f":{number}")
        screen.access = access
        yield screen
    finally:
        os.close(ready)
        if visit:
            visit.close()
        else:
            server.terminate()
        try:
            server.wait(3)
            os.unlink(access)
        except subprocess.TimeoutExpired:  # the login window is still open there, and a later `--view` needs the key
            pass


# --- the picture of the screen, on 127.0.0.1 --------------------------------------------------------------

def _exactly(s: socket.socket, count: int) -> bytes:
    out = b""
    while len(out) < count:
        part = s.recv(count - len(out))
        if not part:
            raise ConnectionError("the other side has gone")
        out += part
    return out


def _admit(viewer: socket.socket, picture: socket.socket) -> bool:
    """The greeting of the VNC protocol, passed on byte by byte, and its result: was the password right? Whatever is not password
    protection (type 2) ends the connection."""
    hello = _exactly(picture, 12)
    viewer.sendall(hello)
    answer = _exactly(viewer, 12)
    if not (hello.startswith(b"RFB 003.") and answer.startswith(b"RFB 003.")):
        raise ConnectionError("this is not VNC")
    picture.sendall(answer)
    if answer[8:11] in (b"003", b"005"):
        kind = _exactly(picture, 4)
        if kind != struct.pack(">I", 2):
            raise ConnectionError("the picture has no password")
        viewer.sendall(kind)
    else:
        kinds = _exactly(picture, _exactly(picture, 1)[0])
        if 2 not in kinds:
            raise ConnectionError("the picture has no password")
        viewer.sendall(b"\x01\x02")
        if _exactly(viewer, 1) != b"\x02":
            raise ConnectionError("the viewer wants no password")
        picture.sendall(b"\x02")
    viewer.sendall(_exactly(picture, 16))
    picture.sendall(_exactly(viewer, 16))
    result = _exactly(picture, 4)
    viewer.sendall(result if result == bytes(4) or answer[8:11] != b"008" else result + bytes(4))
    return result == bytes(4)


def _pair() -> tuple[socket.socket, socket.socket]:
    """Two ends of one connection within this computer. x11vnc wants a TCP connection."""
    with socket.create_server(("127.0.0.1", 0), backlog=1) as door:
        ours = socket.create_connection(door.getsockname(), timeout=5)
        theirs, peer = door.accept()
    if peer != ours.getsockname():
        ours.close()
        theirs.close()
        raise ConnectionError("somebody else came first")
    return ours, theirs


class View:
    """Shows a private screen to one VNC viewer at a time.

    fsh itself waits for the viewer, on 127.0.0.1 only, and starts x11vnc for one connection with a password for one login. After a login
    that password is worth nothing: the next viewer gets another one. The password goes to the user's terminal, for a moment into a file
    of mode 0600 in the profile folder, and nowhere else."""

    def __init__(self, screen: Screen, folder: Path, tell: Callable[[str], None]) -> None:
        self._program = shutil.which("x11vnc")
        if self._program is None:
            raise CliError("BROWSER_UNAVAILABLE", "x11vnc, which shows the picture of the window, is not installed", f"use `ssh -X` without --view, or install x11vnc; {chrome.OWNER_CAN}")
        self._screen, self._folder, self._tell = screen, folder, tell
        self._over = threading.Event()
        self._door = socket.create_server(("127.0.0.1", 0), backlog=1)
        self._door.settimeout(0.3)
        self.port: int = self._door.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._over.set()
        self._thread.join(10)

    def _serve(self) -> None:
        with self._door:
            wrong, password = 0, ""
            while not self._over.is_set():
                if not password:
                    password = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(PASSWORD_LENGTH))
                    self._tell(f"The window is shown at 127.0.0.1:{self.port}. On your own computer: ssh -L {self.port}:127.0.0.1:{self.port} <this computer>, then "
                               f"open 127.0.0.1:{self.port} in a VNC viewer.\nPassword for one login: {password}")
                try:
                    viewer, _ = self._door.accept()
                except TimeoutError:
                    continue
                with viewer:
                    right = self._show(viewer, password)
                if right:
                    password = ""
                elif right is False and (wrong := wrong + 1) >= WRONG_TRIES:
                    self._tell(f"{wrong} wrong passwords: the picture has ended, the window stays open. Call the same command again to see it.")
                    return

    def _show(self, viewer: socket.socket, password: str) -> bool | None:
        """One connection from its greeting to its end. True: the password was right. False: it was wrong. None: it came to neither."""
        picture = theirs = program = right = None
        fd, secret = tempfile.mkstemp(prefix="fsh-view-", dir=self._folder)  # mode 0600; x11vnc deletes it when it has read it (`rm:`)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(password + "\n")
            picture, theirs = _pair()
            env = {**{k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}, "DISPLAY": str(self._screen), "XAUTHORITY": self._screen.access}
            assert self._program
            program = subprocess.Popen([self._program, "-norc", "-inetd", "-display", str(self._screen), "-auth", self._screen.access, "-passwdfile", f"rm:{secret}", "-noremote", "-nocmds", "-noipv6"],
                                       **{**QUIET, "stdin": theirs, "stdout": theirs}, env=env)
            theirs.close()
            viewer.settimeout(120)  # the time to type the password
            picture.settimeout(120)
            right = _admit(viewer, picture)
            if right:
                self._pass_on(viewer, picture)
        except OSError:  # one side has gone or said something else
            pass
        finally:
            for s in (picture, theirs):
                if s:
                    s.close()
            Path(secret).unlink(missing_ok=True)
            if program:
                program.terminate()  # x11vnc, never the window
                try:
                    program.wait(1)
                except subprocess.TimeoutExpired:  # with its viewer gone the real one can wait for ever
                    program.kill()
                    program.wait()
        return right

    def _pass_on(self, viewer: socket.socket, picture: socket.socket) -> None:
        while not self._over.is_set():
            for s in select.select([viewer, picture], [], [], 0.3)[0]:
                data = s.recv(65536)
                if not data:
                    return
                (picture if s is viewer else viewer).sendall(data)


def tell_terminal(text: str) -> None:
    """To the terminal itself, not to standard output or error: those can be a file or an agent."""
    try:
        with open("/dev/tty", "w") as t:
            t.write(text + "\n")
    except OSError:
        raise CliError("USAGE", "--view shows a password and needs a terminal", "call it yourself in a terminal") from None


# --- the login window -------------------------------------------------------------------------------------

def address(url: str) -> str:
    """An address for Chrome's command line, where others can read it: no option, no password."""
    try:
        parts = urlsplit(url)
        fine = parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc and url.isprintable() and " " not in url
    except ValueError:
        fine = False
    if not fine:
        raise CliError("USAGE", "the window opens addresses that start with https:// or http://, without a name or password in them")
    return url


def _open_by(place: chrome.Profile, pid: int) -> bool:
    """Has this Chrome opened the profile? It leaves a link `<computer>-<process>` there."""
    try:
        return os.readlink(place.path / "SingletonLock").endswith(f"-{pid}")
    except OSError:
        return False


def _until_closed(place: chrome.Profile, browser: subprocess.Popen[bytes]) -> None:
    """Until no Chrome has the profile any more. Chrome can start itself anew, and a second one hands its address to the first and ends:
    so the end of one process is not the end of the window."""
    was_open = False
    while (code := browser.poll()) is None or place.browsers():
        was_open = was_open or _open_by(place, browser.pid)
        time.sleep(0.1)
    if code < 0:
        raise CliError("BROWSER_UNAVAILABLE", f"the login window was ended by signal {-code}, not closed", "a login of the last seconds can be lost: look whether you are still logged in")
    if code or not was_open:
        raise CliError("BROWSER_UNAVAILABLE", "Chrome ended before its window was open", "fsh browser doctor says what is missing")


def _open(program: chrome.Program, place: chrome.Profile, addresses: list[str], env: dict[str, str], lock: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen([program.path, f"--user-data-dir={place.path}", *chrome.WINDOW_FLAGS, *(addresses or ["about:blank"])],
                            env=env, pass_fds=(lock,), umask=0o077, **QUIET)  # type: ignore[call-overload]


def _look_again(place: chrome.Profile, window: chrome.Browser) -> None:
    """The picture of a window that is still open on its private screen because fsh ended before it."""
    env = chrome.environment(window.pid)
    access = Path(env.get("XAUTHORITY", ""))
    if access.parent != place.path or not access.is_file():
        raise CliError("WITH_USER", "the login window is already open, on a screen of yours", "close it there first")
    screen = Screen(env["DISPLAY"])
    screen.access = str(access)
    view = View(screen, place.path, tell_terminal)
    try:
        while place.browsers():
            time.sleep(0.2)
    finally:
        view.close()


def user_window(profile: Path, urls: list[str], view: bool) -> None:
    """Opens the login window and returns when the user has closed it. `view`: on a private screen, shown on 127.0.0.1. If fsh is ended
    before, the window stays; with `view` the same call shows it again."""
    program = chrome.installed()
    addresses = [address(u) for u in urls]
    place = chrome.Profile(chrome.private_folder(profile))
    if view and (window := place.window()):
        return _look_again(place, window)
    if not view and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise CliError("BROWSER_UNAVAILABLE", "there is no screen for the window", "connect with `ssh -X`, or use --view", details=[{"path": "screen", "problem": "no DISPLAY"}])
    if view:
        tell_terminal("The login window opens on a private screen.")  # without a terminal the call ends here, before Chrome runs
    lock = chrome.take(place)
    try:
        if not view:
            _until_closed(place, _open(program, place, addresses, chrome.environment_for(os.environ.get("DISPLAY", ""), own=True), lock))
            return
        with virtual_screen(place.path) as screen:
            shown = View(screen, place.path, tell_terminal)
            try:
                _until_closed(place, _open(program, place, addresses, chrome.environment_for(screen), lock))
            finally:
                shown.close()
    finally:
        place.unlock(lock)  # Chrome has the lock too, and keeps it while it runs
