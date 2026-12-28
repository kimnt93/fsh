"""The downloaded Firefox: where it lies, how it starts, and who has the folder of a site.

Two rules stand here (`logic.json`): one process at a time has the folder of a site (SES-R3), and only this Firefox starts, with fixed settings, a
cleared environment and the filter for system calls in each page process (SES-R4). `start` proves the guard before it gives the browser away (BRW-R6).

Playwright drives Firefox through a pipe; no port is open. It reads the settings of the whole process, so `start` is for a command of its own, never
for the helper process (DMN-R5). Linux only: `/proc` tells what really runs."""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, NamedTuple, Protocol

from fsh.core import sites
from fsh.core.output import CliError
from fsh.core.sites import Site

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext

    from fsh.browser.guard import Guard

HOST = "https://cdn.playwright.dev/dbazure/download/playwright"  # the only place the build is loaded from; Playwright has a second one of its own
OLD_AFTER = 45  # days: security fixes come only with a new Playwright
START = 150  # seconds for Firefox to start and to show its first empty page. It takes 3 on a quiet computer and 28 where ten programs want two processors
FILTER = 30  # seconds for a new page process to put on its filter
WINDOW = {"width": 1366, "height": 900}
INSTALL = "fsh browser install"

# What stands in every profile. `dom.serviceWorkers.enabled` is not here and must keep its default: without it Firefox asks the guard about nothing.
SETTINGS: dict[str, str | float | bool] = {
    "media.peerconnection.enabled": False,  # WebRTC: a connection that no guard sees
    "network.webtransport.enabled": False,
    "dom.push.enabled": False,
    "dom.reporting.enabled": False,  # reports that the browser itself sends
    "security.csp.reporting.enabled": False,
    "network.dns.disablePrefetch": True,
    "network.http.speculative-parallel-limit": 0,
    "network.early-hints.enabled": False,  # a server that asks for connections before its answer
    "network.http.redirection-limit": 0,  # Firefox follows nothing: fsh reads where a redirect leads
}


# --- the build --------------------------------------------------------------------------------------------

class Build(NamedTuple):
    revision: str
    version: str


def build() -> Build:
    """The Firefox that belongs to the installed Playwright."""
    import playwright
    listed = json.loads((Path(playwright.__file__).parent / "driver" / "package" / "browsers.json").read_text(encoding="utf-8"))["browsers"]
    return next(Build(b["revision"], b["browserVersion"]) for b in listed if b["name"] == "firefox")


def build_folder() -> Path:
    """A folder of fsh's own: no setting of the caller names another one."""
    return Path.home() / ".local" / "state" / "fsh" / "firefox"


def program() -> Path:
    return build_folder() / f"firefox-{build().revision}" / "firefox" / "firefox"


def _linux() -> None:
    if not sys.platform.startswith("linux"):
        raise CliError("UNSUPPORTED", "the browser of fsh runs on Linux only")


def installed() -> Path:
    _linux()
    path = program()
    if not (os.access(path, os.X_OK) and (path.parents[1] / "INSTALLATION_COMPLETE").exists()):
        raise CliError("BROWSER_MISSING", f"the Firefox of fsh ({build().version}) is not on this computer", f"type `{INSTALL}`: it loads the browser once, without admin rights")
    return path


def install() -> Path:
    """Loads the build once, with Playwright's own command and nothing of the caller's settings: no other host, no other folder, no proxy."""
    _linux()
    from playwright._impl._driver import compute_driver_executable
    folder = build_folder()
    tmp = folder / "tmp"
    tmp.mkdir(mode=0o700, parents=True, exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp), "LANG": "C.UTF-8", "PLAYWRIGHT_BROWSERS_PATH": str(folder), "PLAYWRIGHT_DOWNLOAD_HOST": HOST, "PLAYWRIGHT_SKIP_BROWSER_GC": "1"}
    try:
        done = subprocess.run([*compute_driver_executable(), "install", "firefox"], env=env, cwd=folder, stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=sys.stderr)
    except OSError as e:
        raise CliError("BROWSER_UNAVAILABLE", f"the browser could not be loaded ({type(e).__name__})") from None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if done.returncode:
        raise CliError("BROWSER_UNAVAILABLE", "the browser could not be loaded", f"look at what stands above, then type `{INSTALL}` again", retry_after_sec=60)
    return installed()


def built_on() -> date | None:
    """The day on which this Firefox was built."""
    try:
        found = re.search(r"^BuildID=(\d{8})", (program().parent / "application.ini").read_text(encoding="utf-8"), re.M)
        return datetime.strptime(found[1], "%Y%m%d").date() if found else None
    except (OSError, ValueError):
        return None


def missing_libraries() -> list[str]:
    """The system libraries that this Firefox wants and this computer does not have."""
    folder, out = program().parent, set()
    for file in (folder / "firefox", *sorted(folder.glob("*.so"))):
        try:
            said = subprocess.run(["ldd", str(file)], env={"PATH": "/usr/bin:/bin", "LANG": "C", "LD_LIBRARY_PATH": str(folder)}, capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        out |= {line.split()[0] for line in said.splitlines() if line.rstrip().endswith("not found")}
    return sorted(out)


# --- the processes of this computer -----------------------------------------------------------------------

def _read(pid: int, what: str) -> bytes:
    try:
        return Path("/proc", str(pid), what).read_bytes()
    except OSError:  # it has ended, or it belongs to somebody else
        return b""


def arguments(pid: int) -> list[str]:
    return [os.fsdecode(a) for a in _read(pid, "cmdline").split(b"\0") if a]


def _pids() -> list[int]:
    return [int(n) for n in os.listdir("/proc") if n.isdigit()]


def _status(pid: int, name: str) -> str:
    line = next((x for x in _read(pid, "status").decode(errors="replace").splitlines() if x.startswith(name + ":")), ":")
    return line.split(":", 1)[1].strip()


def family(pid: int) -> list[int]:
    """The process and everything below it."""
    below: dict[int, list[int]] = {}
    for p in _pids():
        below.setdefault(int(_status(p, "PPid") or 0), []).append(p)
    out = [pid]
    for p in out:
        out += below.get(p, [])
    return out


def browsers(folder: Path) -> list[int]:
    """The Firefox processes whose profile lies in this folder."""
    out = []
    for pid in _pids():
        args = arguments(pid)
        if any(a == "-profile" and Path(b).is_relative_to(folder) for a, b in zip(args, args[1:])):
            out.append(pid)
    return out


def users(folder: Path) -> list[int]:
    """Every process that works on this folder: Firefox, and Playwright's driver, which can still start one after fsh is gone. All have their home there."""
    home = b"HOME=" + os.fsencode(folder / "home")
    return sorted({*browsers(folder), *(pid for pid in _pids() if home in _read(pid, "environ").split(b"\0"))})


def _end(folder: Path) -> None:
    """Ends everything that works on this folder and what stands below it. Only its holder calls this."""
    for user in users(folder):
        for pid in family(user):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


# --- SES-R3: one process has the folder of a site ---------------------------------------------------------

def site_folder(site: Site) -> Path:
    """Where the login of a site lies. `~` stands in no name of a site, so the lock and the folders of an import can lie beside it."""
    return sites.browser_folder() / "sites" / site.name


def _beside(folder: Path, what: str) -> Path:
    return folder.with_name(f"{folder.name}~{what}")


class Place(Protocol):
    """What `take` and `give_back` need to know of a folder."""

    def lock(self) -> int | None: ...
    def unlock(self, lock: int) -> None: ...
    def left(self) -> bool: ...
    def end(self) -> None: ...
    def tidy(self) -> None: ...


class Folder:
    """The folder of a site on this computer. Whoever holds the lock beside it may start one Firefox there; the lock ends with its holder. A Firefox
    that outlives a killed fsh belongs to nobody, and the next holder ends it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.new, self.old, self._lock = _beside(path, "new"), _beside(path, "old"), _beside(path, "lock")

    def lock(self) -> int | None:
        fd = os.open(self._lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.path.samestat(os.fstat(fd), os.stat(self._lock)):  # else the file was replaced meanwhile
                return fd
        except (BlockingIOError, FileNotFoundError):
            pass
        os.close(fd)
        return None

    def unlock(self, lock: int) -> None:
        os.close(lock)

    def left(self) -> bool:
        return bool(users(self.path) or users(self.new))

    def end(self) -> None:
        _end(self.path)
        _end(self.new)

    def tidy(self) -> None:
        """After an import that was killed: the login that was there is there again, or the new one is, as a whole."""
        if self.old.exists():
            if self.path.exists():
                shutil.rmtree(self.old)
            else:
                self.old.rename(self.path)
        shutil.rmtree(self.new, ignore_errors=True)

    def swap(self) -> None:
        """The folder of the import takes the place of the older one. `tidy` goes on wherever this is cut off."""
        if self.path.exists():
            self.path.rename(self.old)
        self.new.rename(self.path)
        shutil.rmtree(self.old, ignore_errors=True)


def take(place: Place, patience: float = 5) -> int | None:
    """The right to use the folder, or None when another process has it. A Firefox that nobody holds gets a moment to end by itself."""
    lock = place.lock()
    if lock is None:
        return None
    try:
        until = time.monotonic() + patience
        while place.left():
            if time.monotonic() > until:
                place.end()
            time.sleep(0.05)
        place.tidy()
    except BaseException:
        place.unlock(lock)
        raise
    return lock


@contextmanager
def undisturbed() -> Iterator[None]:
    """For putting things back: a second Ctrl-C, a kill or a closed terminal does not cut it off. What stands inside ends by itself, and soon."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for s, old in before.items():
            signal.signal(s, old)


@contextmanager
def held(site: Site) -> Iterator[Folder]:
    """The folder of a site, for this process alone."""
    place = Folder(sites.private_folder(site_folder(site).parent) / site.name)
    lock = take(place)
    if lock is None:
        raise CliError("SITE_BUSY", f"another command has {site.name}: an import or a session", "wait until it has ended", retry_after_sec=30)
    try:
        yield place
    finally:
        with undisturbed():
            try:
                place.end()
                place.tidy()  # a login that the site has not accepted does not stay here
            finally:
                place.unlock(lock)


@contextmanager
def empty(site: Site) -> Iterator[Folder]:
    """A folder for one session with an open source; it is deleted afterwards. One that a killed session left behind goes first."""
    parent = sites.private_folder(site_folder(site).parent)
    for lock_file in parent.glob("*~open-*~lock"):
        rest = Folder(lock_file.with_name(lock_file.name.removesuffix("~lock")))
        if (lock := take(rest, 0)) is not None:
            _forget(rest)
            rest.unlock(lock)
    place = Folder(parent / f"{site.name}~open-{secrets.token_hex(6)}")
    lock = take(place)
    assert lock is not None
    try:
        yield place
    finally:
        with undisturbed():
            try:
                place.end()
                _forget(place)
            finally:
                place.unlock(lock)


def _forget(place: Folder) -> None:
    for path in (place.path, place.new, place.old):
        shutil.rmtree(path, ignore_errors=True)
    place._lock.unlink(missing_ok=True)


def forget(site: Site) -> bool:
    """Deletes the folder of a site with its login. Only fsh's copy: the site is not told. False: there was none."""
    if not site_folder(site).parent.exists():
        return False
    with held(site) as place:
        there = place.path.exists()
        if there:
            shutil.rmtree(place.path)
        return there


def forget_all() -> None:
    """Deletes every login, also the profile of the Chrome from before, but not the switches and counts. Nothing goes while anybody has one of the folders."""
    folder = sites.private_folder(sites.browser_folder())
    old = next((pid for pid in _pids() if f"--user-data-dir={folder}" in arguments(pid)), None)
    if old is not None:
        raise CliError("SITE_BUSY", "the Chrome window of the earlier version is still open", "close it first")
    places = [Folder(folder / "sites" / name) for name in sorted({p.name.partition("~")[0] for p in (folder / "sites").glob("*")})]
    locks: list[tuple[Folder, int]] = []
    try:
        for place in places:
            lock = take(place)
            if lock is None:
                raise CliError("SITE_BUSY", f"another command has {place.path.name}: an import or a session. Nothing was deleted", "wait until it has ended", retry_after_sec=30)
            locks.append((place, lock))
        for path in folder.iterdir():
            if path.name.startswith(sites.sites_file().name):
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    finally:
        for place, lock in locks:
            place.unlock(lock)


# --- SES-R4: how Firefox runs -----------------------------------------------------------------------------

def environment(folder: Path) -> dict[str, str]:
    """All that Playwright's driver and Firefox learn of the caller: no proxy, no key log, no debug setting, no library to load, and a home folder that is empty."""
    return {"PATH": "/usr/bin:/bin", "HOME": str(folder / "home"), "TMPDIR": str(folder / "tmp"), "LANG": "C.UTF-8"}


@contextmanager
def _only(env: dict[str, str]) -> Iterator[None]:
    """This process has only these settings while Playwright reads them and copies them for its driver. `DEBUGP` never comes back: Playwright
    asks for it at every message and then prints it, and cookies are in them."""
    before = {k: v for k, v in os.environ.items() if k != "DEBUGP"}
    os.environ.clear()
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def unprotected_pages(browser: int) -> list[int] | None:
    """The page processes without the filter for system calls. None: no page process is there yet."""
    pages = [p for p in family(browser) if (line := " ".join(arguments(p))).endswith(" tab") and " -contentproc " in line]  # a forked one writes its line as one text
    return [p for p in pages if _status(p, "Seccomp") != "2"] if pages else None


def open_ports(pids: list[int]) -> list[str]:
    """The addresses at which these processes wait for connections, as `/proc/net/tcp` writes them."""
    waiting = {}
    for table in ("tcp", "tcp6"):
        for line in Path("/proc/self/net", table).read_text().splitlines()[1:]:
            cells = line.split()
            if cells[3] == "0A":
                waiting[f"socket:[{cells[9]}]"] = cells[1]
    out = set()
    for pid in pids:
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                out.add(waiting.get(os.readlink(f"/proc/{pid}/fd/{fd}")))
        except OSError:  # it has ended
            continue
    return sorted(a for a in out if a)


class Browser:
    """One running Firefox with one guard. `close` ends it, also when a page hangs."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.context: BrowserContext
        self.guard: Guard
        self.pid = 0
        self._driver: Any = None
        self._closed = False
        self.late = False  # fsh has ended this Firefox because it took too long
        # `fsh.cli` leaves SIGPIPE to the system. A driver that dies would then end fsh at the next word to it, without an answer and with nothing put back.
        self._pipe = signal.signal(signal.SIGPIPE, signal.SIG_IGN) if threading.current_thread() is threading.main_thread() else None

    def check(self, seconds: float = FILTER) -> None:
        """SES-R4, on what really runs. Asked after the start and after every step: a page of another host gets a process of its own."""
        until = time.monotonic() + seconds
        while (bare := unprotected_pages(self.pid)) is None or bare:  # a process that has just started gets its filter in a moment
            if time.monotonic() > until:
                raise CliError("BROWSER_UNAVAILABLE", "a page process of Firefox runs without its filter for system calls", "fsh opens nothing without it; `fsh browser doctor` tries it again")
            time.sleep(0.05)

    @contextmanager
    def within(self, seconds: float) -> Iterator[None]:
        """A page can hang for ever, and Playwright then waits for ever. After this time Firefox is ended, and the waiting call fails."""
        def end() -> None:
            self.late = True
            _end(self.folder)
        timer = threading.Timer(seconds, end)
        timer.daemon = True
        timer.start()
        try:
            yield
        finally:
            timer.cancel()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._driver is not None:
                with self.within(10):
                    try:
                        if not hasattr(self, "guard") or self.guard.leave():
                            self.context.close()  # writes the cookies down; no page is there any more that could send something
                        else:
                            _end(self.folder)
                    except Exception:  # noqa: BLE001 - it has gone already; `_end` makes sure
                        pass
                    self._driver.stop()
        finally:
            _end(self.folder)
            shutil.rmtree(self.folder / "tmp", ignore_errors=True)
            if self._pipe is not None:
                signal.signal(signal.SIGPIPE, self._pipe)


def _failed(why: str, late: bool = False) -> CliError:
    """The error for a Firefox that did not start: it was too slow, it lacks a library, or it ended. The text of Playwright holds a command line and can hold
    more, so it is not shown."""
    from fsh.browser.guard import too_slow
    if late:
        return too_slow(f"Firefox did not start within {START} seconds")
    if "error while loading shared libraries" in why or "missing dependencies" in why:
        return CliError("BROWSER_UNAVAILABLE", "Firefox did not start: libraries of the system are missing", "`fsh browser doctor` names them; the owner of this computer installs them")
    return CliError("BROWSER_UNAVAILABLE", "Firefox ended while it started", "`fsh browser doctor` says what is missing and tries it again")


def start(folder: Path, site: Site) -> Browser:
    """The one way to a browser: this Firefox on a private folder, its environment cleared, its settings fixed, its guard proved.

    The caller holds the folder (`held` or `empty`) and calls `close`. The guard lets pages of `site` through and nothing else."""
    path = installed()
    folder = sites.private_folder(folder)
    for part in ("profile", "home", "tmp"):
        (folder / part).mkdir(mode=0o700, exist_ok=True)
    (folder / "profile" / "prefs.js").unlink(missing_ok=True)  # what an earlier Firefox has kept: only `SETTINGS` count
    env = environment(folder)
    browser = Browser(folder)
    from playwright.sync_api import Error, TimeoutError

    from fsh.browser.guard import PROOF, Guard, too_slow
    try:
        with _only(env):
            from playwright._impl.utils.debug_logger import debug_logger
            from playwright.sync_api import sync_playwright
            debug_logger.__init__()  # it reads DEBUG when it is imported, which can have been earlier; with DEBUG it prints every message
            browser._driver = sync_playwright().start()
            try:
                with browser.within(START + 15):  # Playwright gives up first
                    browser.context = browser._driver.firefox.launch_persistent_context(str(folder / "profile"), executable_path=str(path), headless=True, env=env,  # type: ignore[arg-type]
                                                                                        firefox_user_prefs=SETTINGS, accept_downloads=False, viewport=WINDOW, timeout=START * 1000)  # type: ignore[arg-type]
            except Error as e:
                raise _failed(str(e), browser.late or isinstance(e, TimeoutError)) from None
        browser.pid = next(iter(browsers(folder)), 0)
        if not browser.pid:
            raise _failed("")
        browser.check()
        if ports := open_ports([int(_status(browser.pid, "PPid")), *family(browser.pid)]):
            raise CliError("BROWSER_UNAVAILABLE", f"Firefox or its driver waits for connections at {', '.join(ports)}")
        browser.guard = Guard(browser.context, site)
        try:
            with browser.within(PROOF + 45):
                browser.guard.prove()
        except Error as e:
            if browser.late:
                raise too_slow("Firefox did not answer any more") from None
            raise _failed(str(e)) from None
    except BaseException:
        browser.close()
        raise
    return browser
