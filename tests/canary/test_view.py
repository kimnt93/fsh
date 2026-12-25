"""The private screen and its picture on 127.0.0.1. The same tests run with a stand-in for x11vnc and, where it is installed, with the real one."""

from __future__ import annotations

import fcntl
import os
import pty
import re
import shutil
import signal
import socket
import subprocess
import sys
import termios
import threading
from pathlib import Path

import pytest

from fsh.browser import chrome, window
from fsh.core.output import CliError
from tests.canary import tools, vnc
from tests.canary.tools import until

needs_xvfb = pytest.mark.skipif(not shutil.which("Xvfb"), reason="needs Xvfb")


# --- the screen -------------------------------------------------------------------------------------------

@needs_xvfb
def test_the_private_screen_opens_only_for_its_key(tmp_path):
    with window.virtual_screen(tmp_path) as screen:
        number = screen[1:]
        assert Path(screen.access).stat().st_mode & 0o777 == 0o600
        for key in (b"", os.urandom(16)):
            with pytest.raises(CliError, match="refused its own key"):
                window._visit(number, key)
        servers = [p for p in chrome.family(os.getpid()) if "Xvfb" in " ".join(chrome.arguments(p)[:1])]
        assert len(servers) == 1 and chrome.open_ports(servers) == []
        asked = subprocess.run(["xdpyinfo"], env={"PATH": os.environ["PATH"], "DISPLAY": screen, "XAUTHORITY": screen.access}, capture_output=True) if shutil.which("xdpyinfo") else None
        assert asked is None or asked.returncode == 0
    assert not chrome.arguments(servers[0]) and list(tmp_path.iterdir()) == []


@needs_xvfb
def test_a_refused_stranger_does_not_end_the_screen(tmp_path):
    with window.virtual_screen(tmp_path) as screen:
        with pytest.raises(CliError):
            window._visit(screen[1:], b"")
        window._visit(screen[1:], Path(screen.access).read_bytes()[-16:]).close()


# --- the picture ------------------------------------------------------------------------------------------

@pytest.fixture(params=["stand-in", pytest.param("real", marks=pytest.mark.real_view)])
def view(request, tmp_path, monkeypatch):
    """A picture of a private screen, and all that was said to the user's terminal."""
    if not shutil.which("Xvfb"):
        pytest.skip("needs Xvfb")
    if request.param == "stand-in":
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin/x11vnc").write_text(vnc.STAND_IN)
        (tmp_path / "bin/x11vnc").chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    folder = tmp_path / "profile"
    folder.mkdir(mode=0o700)
    said: list[str] = []
    with window.virtual_screen(folder) as screen:
        v = window.View(screen, folder, said.append)
        v.said, v.folder = said, folder
        yield v
        v.close()


def told(said: list[str], number: int) -> str:
    """The password that was told as the `number`th."""
    words = lambda: re.findall(r"Password for one login: ([A-Za-z0-9]{8})", "".join(said))
    until(lambda: len(words()) >= number, why="no password was told")
    return words()[number - 1]


def test_the_picture_listens_on_this_computer_only(view):
    def ports() -> list[str]:
        return chrome.open_ports(chrome.family(os.getpid()))
    assert ports() == [f"0100007F:{view.port:04X}"]
    viewer = vnc.Viewer(view.port, told(view.said, 1))
    assert viewer.right and ports() == [f"0100007F:{view.port:04X}"], "x11vnc waits for connections of its own"
    viewer.close()
    for family, host in ((socket.AF_INET, "127.0.0.2"), (socket.AF_INET6, "::1")):
        with socket.socket(family, socket.SOCK_STREAM) as s, pytest.raises(OSError):
            s.settimeout(2)
            s.connect((host, view.port))


def test_the_right_password_works_once_and_a_wrong_one_never(view):
    first = told(view.said, 1)
    assert re.fullmatch(r"[A-Za-z0-9]{8}", first)
    wrong = vnc.Viewer(view.port, first[::-1] if first != first[::-1] else "x" * 8)
    assert not wrong.right
    wrong.close()
    viewer = vnc.Viewer(view.port, first)
    assert viewer.right and viewer.size == chrome.WINDOW
    viewer.close()
    second = told(view.said, 2)
    assert second != first
    again = vnc.Viewer(view.port, first)
    assert not again.right, "a used password works again"
    again.close()
    viewer = vnc.Viewer(view.port, second)
    assert viewer.right
    viewer.close()


def test_three_wrong_passwords_end_the_picture(view):
    told(view.said, 1)
    for _ in range(window.WRONG_TRIES):
        viewer = vnc.Viewer(view.port, "wrong-00")
        assert not viewer.right
        viewer.close()
    until(lambda: "3 wrong passwords" in view.said[-1])
    view._thread.join(10)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", view.port), timeout=2)


def test_the_password_stands_nowhere(view):
    password = {"password": told(view.said, 1)}
    viewer = vnc.Viewer(view.port, password["password"])  # x11vnc runs now, and has read its file
    assert viewer.right
    assert tools.in_processes(password) == [] and tools.places(view.folder, password) == []
    viewer.close()


def test_a_viewer_that_says_nothing_or_leaves_is_no_wrong_password(view):
    for _ in range(window.WRONG_TRIES + 1):
        socket.create_connection(("127.0.0.1", view.port), timeout=5).close()
    viewer = vnc.Viewer(view.port, told(view.said, 1))
    assert viewer.right
    viewer.close()


# --- the whole command with --view ---------------------------------------------------------------------------

class Terminal:
    """A command in a terminal of its own, and what stood there."""

    def __init__(self, c: tools.Computer, code: str, **env: str) -> None:
        ours, theirs = pty.openpty()

        def own() -> None:
            os.setsid()
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)
        head = f"from fsh.browser import chrome, window\nchrome.PROGRAMS = (chrome.Program('Test Chrome', {c.chrome!r}),)\n"
        self.p = subprocess.Popen([sys.executable, "-c", head + code], env=c.env(**env), stdin=theirs, stdout=theirs, stderr=theirs, preexec_fn=own)
        os.close(theirs)
        self.said: list[str] = []
        c.started.append(self.p)
        threading.Thread(target=self._read, args=(ours,), daemon=True).start()

    def _read(self, fd: int) -> None:
        try:
            while data := os.read(fd, 4096):
                self.said.append(data.decode(errors="replace"))
        except OSError:
            pass
        os.close(fd)

    def port(self, number: int = 1) -> int:
        told(self.said, number)
        return int(re.findall(r"shown at 127\.0\.0\.1:(\d+)", self.text())[number - 1])

    def text(self) -> str:
        return "".join(self.said)


@needs_xvfb
def test_the_picture_ends_with_the_window_and_never_ends_it(here):
    (here.plan / "bin").mkdir()
    (here.plan / "bin/x11vnc").write_text(vnc.STAND_IN)
    (here.plan / "bin/x11vnc").chmod(0o755)
    path = f"{here.plan / 'bin'}:{here.env()['PATH']}"
    command = "window.user_window(chrome.profile_folder(), [], True)"
    first = Terminal(here, command, PATH=path, DISPLAY="")
    port = first.port()
    until(lambda: (here.profile / "SingletonLock").is_symlink())
    pid = here.chromes()[0]["pid"]
    assert here.chromes()[0]["env"]["DISPLAY"].startswith(":")
    for _ in range(window.WRONG_TRIES):
        vnc.Viewer(port, "wrong-00").close()
    until(lambda: "the picture has ended" in first.text())
    assert chrome.arguments(pid) and first.p.poll() is None
    first.p.send_signal(signal.SIGKILL)
    first.p.wait()

    second = Terminal(here, command, PATH=path, DISPLAY="")  # the same call shows the window that is still open
    port = second.port()
    viewer = vnc.Viewer(port, told(second.said, 1))
    assert viewer.right and chrome.arguments(pid) and len(here.chromes()) == 1
    here.close_window()
    assert second.p.wait(20) == 0, second.text()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2)


@pytest.mark.real_view
def test_a_real_window_on_the_private_screen(with_chrome):
    """Real Chrome, Xvfb and x11vnc: the window goes on when fsh is killed, the same call shows it again, and all of it ends with the window."""
    c = with_chrome
    with tools.Site() as site:
        command = f"window.user_window(chrome.profile_folder(), [{site.url + '/'!r}], True)"
        first = Terminal(c, command, DISPLAY="", XAUTHORITY="")
        viewer = vnc.Viewer(first.port(), told(first.said, 1))
        assert viewer.right and viewer.size == chrome.WINDOW
        assert site.ready.wait(60)
        viewer.close()
        window_pids = [b.pid for b in chrome.Profile(c.profile).browsers()]
        first.p.send_signal(signal.SIGKILL)
        first.p.wait()
        second = Terminal(c, command, DISPLAY="", XAUTHORITY="")
        port = second.port()
        viewer = vnc.Viewer(port, told(second.said, 1))
        assert viewer.right and viewer.size == chrome.WINDOW
        assert set(window_pids) & {b.pid for b in chrome.Profile(c.profile).browsers()}, "this is another window"
        screens = {p for p in chrome._pids() if "Xvfb" in " ".join(chrome.arguments(p)[:1]) and str(c.profile) in " ".join(chrome.arguments(p))}
        assert len(screens) == 1
        site.close.set()
        assert second.p.wait(30) == 0, second.text()
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=2)
        until(lambda: not any(chrome.arguments(p) for p in screens), why="the private screen stays")


def test_without_a_terminal_there_is_no_picture(here):
    _, err = here.python("window.user_window(chrome.profile_folder(), [], True)").communicate(timeout=30)
    assert "needs a terminal" in err and here.chromes() == []
