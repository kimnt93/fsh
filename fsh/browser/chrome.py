"""The profile folder, who has it, and the start of Chrome for the agent.

Four rules stand here (`logic.json`): no session value leaves the profile (SES-R1); the profile has mode 0700 and lies outside fsh's home
folder and any git checkout (SES-R2); agent and user never have it at the same time (SES-R3); Chrome starts with its sandbox, Playwright's
own flags and a window size, nothing else (SES-R4).

`start` is for a process of its own, the reader: Playwright reads settings of the whole process. Linux only: `/proc` tells what really runs."""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, NamedTuple, Protocol, Sequence

from fsh.core import config
from fsh.core.output import CliError

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext

WINDOW = (1366, 900)
LOCK = "fsh.lock"
DRIVER_TMP = "fsh-driver"  # the temporary folder of Playwright's driver: inside the profile, because files of pages could land there
MARK = "FSH_DRIVER_OF"  # in the environment of the driver: the profile it works on
OWNER_CAN = "scripts/setup_browser.sh shows the steps; only the owner of this computer runs them"


# --- the installed browser --------------------------------------------------------------------------------

class Program(NamedTuple):
    name: str
    path: str


# The programs themselves, not their start scripts: a script can add flags, and PATH decides nothing here.
PROGRAMS = (
    Program("Google Chrome", "/opt/google/chrome/chrome"),
    Program("Brave", "/opt/brave.com/brave/brave"),
    Program("Microsoft Edge", "/opt/microsoft/msedge/msedge"),
    Program("Chromium", "/usr/lib/chromium/chromium"),
    Program("Chromium", "/usr/lib64/chromium-browser/chromium-browser"),
)


def find() -> Program | None:
    return next((p for p in PROGRAMS if os.access(p.path, os.X_OK)), None)


def installed() -> Program:
    if not sys.platform.startswith("linux"):
        raise CliError("UNSUPPORTED", "the browser of fsh runs on Linux only")
    found = find()
    if found is None:
        raise CliError("BROWSER_MISSING", "no Chrome, Brave, Edge or Chromium is installed", OWNER_CAN)
    return found


# --- SES-R2: the profile folder ---------------------------------------------------------------------------

def profile_folder() -> Path:
    return Path.home() / ".local" / "state" / "fsh" / "browser"


def unsafe_place(profile: Path, home: Path) -> str | None:
    """Why this is no place for a login, or None. `home` is fsh's home folder: backups and `fsh home move` copy what lies there."""
    if not profile.is_absolute():
        return "it is not an absolute path"
    real, home = profile.resolve(), home.resolve()
    if real.is_relative_to(home) or home.is_relative_to(real):
        return f"it is not apart from fsh's home folder {home}"
    checkout = next((p for p in (real, *real.parents) if os.path.lexists(p / ".git")), None)
    return f"it lies in the git checkout {checkout}" if checkout else None


def unsafe_folder(found: os.stat_result, user: int) -> str | None:
    """Why this folder does not protect a login, or None. `found` comes from `lstat`."""
    if stat.S_ISLNK(found.st_mode):
        return "it is a symbolic link"
    if not stat.S_ISDIR(found.st_mode):
        return "it is not a folder"
    if found.st_uid != user:
        return "it belongs to another user"
    mode = stat.S_IMODE(found.st_mode) & 0o777
    return f"its mode is {mode:04o}, not 0700" if mode != 0o700 else None


def private_folder(profile: Path, home: Path | None = None) -> Path:
    """The real path of the profile folder; it is made when it is missing. Refused when it would not protect a login."""
    why = unsafe_place(profile, home or config.data_dir())
    if why is None:
        profile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.mkdir(profile, 0o700)  # with its mode at once: there is no moment in which others can open it
        except FileExistsError:
            pass
        why = unsafe_folder(os.lstat(profile), os.geteuid())
    if why:
        raise CliError("UNSUPPORTED", f"the browser folder {profile} is not safe for a login: {why}", "correct this by hand; fsh changes and deletes nothing there")
    return profile.resolve()


# --- the processes of this computer -----------------------------------------------------------------------

def _read(pid: int, what: str) -> bytes:
    try:
        return Path("/proc", str(pid), what).read_bytes()
    except OSError:  # it has ended, or it belongs to somebody else
        return b""


def arguments(pid: int) -> list[str]:
    return [os.fsdecode(a) for a in _read(pid, "cmdline").split(b"\0") if a]


def environment(pid: int) -> dict[str, str]:
    return dict(os.fsdecode(e).split("=", 1) for e in _read(pid, "environ").split(b"\0") if b"=" in e)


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


# --- SES-R3: who has the profile --------------------------------------------------------------------------

class Browser(NamedTuple):
    """A process that uses the profile: Chrome, or the driver that can still start one."""

    pid: int
    agent: bool  # a program drives it; else it is the user's window


class Place(Protocol):
    """What `take` and `give_back` need to know of the profile."""

    def lock(self) -> int | None: ...
    def unlock(self, lock: int) -> None: ...
    def browsers(self) -> list[Browser]: ...
    def wait(self) -> bool: ...


class Profile:
    """The profile on this computer.

    Chrome has it, not fsh: Chrome goes on when fsh is killed. So the lock says only who may start one now, and the list of processes says
    who still has it. The user's Chrome also inherits the lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._until = 0.0

    def lock(self) -> int | None:
        fd = os.open(self.path / LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.path.samestat(os.fstat(fd), os.stat(self.path / LOCK)):  # else the file was replaced meanwhile
                return fd
        except (BlockingIOError, FileNotFoundError):
            pass
        os.close(fd)
        return None

    def unlock(self, lock: int) -> None:
        os.close(lock)

    def browsers(self) -> list[Browser]:
        out = []
        for pid in _pids():
            args = arguments(pid)
            of = [a.split("=", 1)[1] for a in args if a.startswith("--user-data-dir=")]
            if any(os.path.realpath(f) == str(self.path) for f in of):
                out.append(Browser(pid, any(a.startswith("--remote-debugging-") for a in args)))
            elif not of and environment(pid).get(MARK) == str(self.path):
                out.append(Browser(pid, True))
        return out

    def wait(self) -> bool:
        """A moment; False when a Chrome that should have ended is still there after ten seconds."""
        self._until = self._until or time.monotonic() + 10
        time.sleep(0.05)
        return time.monotonic() < self._until

    def window(self) -> Browser | None:
        """The user's open window."""
        return next((b for b in self.browsers() if not b.agent), None)


def take(place: Place) -> int:
    """The right to start one browser on the profile. First the lock, so that nobody else starts one; then a look for one that still runs."""
    lock = place.lock()
    found = place.browsers()
    if lock is not None and not found:
        return lock
    if lock is not None:
        place.unlock(lock)
    if any(not b.agent for b in found):
        raise CliError("WITH_USER", "the user has the browser: the login window is open", "wait until the user has closed it")
    raise CliError("CONFLICT", "the agent has the browser, or another command is about to open it", "close it first, or try again in a moment", retry_after_sec=5)


def give_back(place: Place, lock: int) -> None:
    """After the browser: the lock goes when no browser has the profile any more."""
    try:
        while place.browsers() and place.wait():
            pass
    finally:
        place.unlock(lock)


# --- SES-R4: how Chrome runs ------------------------------------------------------------------------------

# What Playwright 1.66.1 gives every Chrome (`chromiumSwitches` in its driver); `tests/unit/test_browser_rules.py` compares it with the library.
PLAYWRIGHT_FLAGS = frozenset({
    "--disable-field-trial-config", "--disable-background-networking", "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows", "--disable-back-forward-cache", "--disable-breakpad",
    "--disable-component-extensions-with-background-pages", "--disable-component-update", "--no-default-browser-check",
    "--disable-default-apps", "--disable-dev-shm-usage", "--disable-edgeupdater", "--disable-extensions", "--allow-pre-commit-input",
    "--disable-hang-monitor", "--disable-ipc-flooding-protection", "--disable-popup-blocking", "--disable-prompt-on-repost",
    "--disable-renderer-backgrounding", "--disable-updater-scheduler", "--force-color-profile=srgb", "--metrics-recording-only",
    "--optimization-guide-performance-class=8", "--no-first-run", "--password-store=basic", "--use-mock-keychain", "--no-service-autorun",
    "--disable-search-engine-choice-screen", "--unsafely-disable-devtools-self-xss-warnings", "--enable-unsafe-swiftshader",
    "--edge-skip-compat-layer-relaunch", "--disable-stack-profiler", "--disable-infobars", "--disable-sync", "--do-not-de-elevate",
})
FEATURE_LISTS = ("--disable-features", "--enable-features")  # Playwright's too, with long values
# The login window: no control channel, no sync, no crash files. The first five are Playwright's too.
WINDOW_FLAGS = ("--password-store=basic", "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-breakpad",
                f"--window-size={WINDOW[0]},{WINDOW[1]}")


def foreign_flags(args: Sequence[str], profile: Path) -> list[str]:
    """What stands on Chrome's command line besides Playwright's own flags, a window size and this profile."""
    def known(arg: str) -> bool:
        name, _, value = arg.partition("=")
        if name in FEATURE_LISTS:
            return "AutomationControlled" not in value
        if name == "--window-size":
            return len(sides := value.split(",")) == 2 and all(s.isascii() and s.isdigit() for s in sides)
        return arg in PLAYWRIGHT_FLAGS or arg in (f"--user-data-dir={profile}", "--remote-debugging-pipe", "about:blank")
    return [a for a in args if not known(a)]


def unprotected_pages(browser: int) -> list[int] | None:
    """The page processes of Chrome that are not in its sandbox: a sandboxed one has a list of processes of its own and a filter for system
    calls. None: no page process is there yet."""
    depth = len(_status(browser, "NSpid").split())
    pages = [p for p in family(browser) if "--type=renderer" in " ".join(arguments(p)).split()]
    if not pages:
        return None
    return [p for p in pages if not (len(_status(p, "NSpid").split()) > depth and _status(p, "Seccomp") == "2")]


def open_ports(pids: Sequence[int]) -> list[str]:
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
        except OSError:  # a sandboxed process shows its files to nobody, and cannot open a port
            continue
    return sorted(a for a in out if a)


def environment_for(screen: str, own: bool = False) -> dict[str, str]:
    """What Chrome learns of the caller: no proxy, no debug setting, no key log, no library to load. `own` is the screen the user sits at."""
    names = ["HOME", "USER", "LOGNAME", "PATH", "LANG", "LANGUAGE", "TZ", "TMPDIR", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS"]
    if own:
        names += ["WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XMODIFIERS", "GTK_IM_MODULE", "QT_IM_MODULE"]
    env = {n: v for n, v in os.environ.items() if n in names or n.startswith("LC_")}
    access = getattr(screen, "access", None) or os.environ.get("XAUTHORITY")
    return {**env, **({"DISPLAY": str(screen)} if screen else {}), **({"XAUTHORITY": access} if access else {})}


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


def failed(why: str) -> CliError:
    """The error for a Chrome that did not start; `details` names the missing part for `fsh browser doctor`."""
    text = why.lower()
    if "sandbox" in text:
        part, hint = "sandbox", f"the system gives this browser no sandbox, and fsh starts none without it; {OWNER_CAN}"
    elif "x server" in text or "$display" in text or "ozone" in text:
        part, hint = "screen", "install Xvfb, or call this where a screen is"
    else:
        part, hint = "browser", "fsh browser doctor says what is missing"
    return CliError("BROWSER_UNAVAILABLE", f"Chrome did not start ({part})", hint, details=[{"path": part, "problem": f"Chrome did not start: {part}"}])


def _check(place: Profile, seconds: float = 10) -> None:
    """The running Chrome, not the arguments that were passed: Playwright and the system add their own."""
    found = [b.pid for b in place.browsers() if f"--user-data-dir={place.path}" in arguments(b.pid) and not any(a.startswith("--type=") for a in arguments(b.pid))]
    if len(found) != 1:
        raise CliError("BROWSER_UNAVAILABLE", f"{len(found)} Chrome processes use the profile, expected 1")
    browser, until = found[0], time.monotonic() + seconds
    if foreign := foreign_flags(arguments(browser)[1:], place.path):
        raise CliError("BROWSER_UNAVAILABLE", f"Chrome runs with flags that fsh does not allow: {', '.join(f.split('=')[0] for f in foreign)}", "look for a policy or start script that adds them")
    while (pages := unprotected_pages(browser)) is None and time.monotonic() < until:
        time.sleep(0.05)
    if pages is None or pages:
        raise failed("no usable sandbox")
    if ports := open_ports([int(_status(browser, "PPid")), *family(browser)]):
        raise CliError("BROWSER_UNAVAILABLE", f"Chrome or its driver waits for connections at {', '.join(ports)}")


def _driver(folder: Path, env: dict[str, str]) -> Any:
    """Playwright's driver. It knows only three settings of the caller, and its environment names the profile (`MARK`)."""
    tmp = folder / DRIVER_TMP
    tmp.mkdir(mode=0o700, exist_ok=True)
    with _only({**{k: env[k] for k in ("HOME", "PATH", "LANG") if k in env}, "TMPDIR": str(tmp), MARK: str(folder)}):
        from playwright._impl.utils.debug_logger import debug_logger
        from playwright.sync_api import sync_playwright
        debug_logger.__init__()  # it reads DEBUG when it is imported, which can have been earlier; with DEBUG it prints every message
        return sync_playwright().start()


def _launch(driver: Any, program: Program, folder: Path, env: dict[str, str]) -> BrowserContext:
    from playwright.sync_api import Error
    try:
        return driver.chromium.launch_persistent_context(
            str(folder), executable_path=program.path, headless=False, chromium_sandbox=True, no_viewport=True, accept_downloads=False,
            args=[f"--window-size={WINDOW[0]},{WINDOW[1]}"], env=env, timeout=30_000)
    except Error as e:
        raise failed(str(e)) from None  # its text has the whole command line and what Chrome printed


def start(profile: Path, screen: str) -> BrowserContext:
    """Chrome for the agent, held through a pipe. `screen` is what `DISPLAY` says, best from `window.virtual_screen`. `close()` of the
    answer ends Chrome and the driver and gives the profile back."""
    program = installed()
    place = Profile(private_folder(profile))
    lock = take(place)
    driver: Any = None
    ended = False

    def end() -> None:
        nonlocal ended
        if ended:
            return
        ended = True
        try:
            if driver is not None:
                driver.stop()
            shutil.rmtree(place.path / DRIVER_TMP, ignore_errors=True)
        finally:
            give_back(place, lock)

    try:
        env = environment_for(screen)
        driver = _driver(place.path, env)
        context = _launch(driver, program, place.path, env)
        _check(place)
    except BaseException:
        end()
        raise
    close = context.close

    def close_all(**kw: Any) -> None:
        try:
            if not ended:
                close(**kw)
        finally:
            end()

    context.close = close_all  # type: ignore[method-assign]
    return context


# --- logging out ------------------------------------------------------------------------------------------

def _origins(folder: Path, hosts: Sequence[str]) -> set[str]:
    """Every origin of these hosts, and of the names below them, that the profile knows: from its history and from the names in its stores.
    A digit behind a port can belong to the next value in the file, so every start of the digits counts, as far as it is a port: one too many
    deletes nothing of another site, and an impossible one makes Chrome refuse the whole log-out."""
    of_hosts = "(?:[a-z0-9_-]+\\.)*(?:" + "|".join(re.escape(h) for h in hosts) + ")"
    out = {f"https://{prefix}{h}" for h in hosts for prefix in ("", "www.", "m.")}
    address = re.compile(rf"(https?)(?:://|_)({of_hosts})(?![a-z0-9.-])(?:[:_]([1-9][0-9]*))?", re.I)  # `https_x.com_0` is a folder of IndexedDB
    for store in ("History", "Local Storage", "Session Storage", "IndexedDB", "Service Worker"):
        for path in (p for root in folder.glob(f"*/{store}") for p in (root, *root.rglob("*"))):
            found = [path.name.encode()]
            if path.is_file() and not path.is_symlink():
                found.append(path.read_bytes())
            for text in found:
                for m in address.finditer(text.decode("latin-1")):
                    digits = m[3] or ""
                    ports = [f":{digits[:n]}" for n in range(1, min(len(digits), 5) + 1) if int(digits[:n]) <= 65535]
                    out |= {f"{m[1]}://{m[2]}{port}".lower() for port in ports or [""]}
    return out


def forget(profile: Path, hosts: Sequence[str], screen: str) -> int:
    """Deletes the cookies and the storage of these hosts and of all names below them; nothing of any other site. Says how many cookies went;
    their names and values are never told (SES-R1). Old bytes can stay in the history and the cache."""
    folder = private_folder(profile)
    origins = _origins(folder, hosts)
    mine = re.compile(r"^\.?(?:.+\.)?(?:" + "|".join(re.escape(h) for h in hosts) + ")$")
    context = start(folder, screen)
    try:
        cookies = [c for c in context.cookies() if mine.match(c.get("domain", ""))]
        origins |= {f"https://{c.get('domain', '').lstrip('.')}" for c in cookies}
        context.clear_cookies(domain=mine)
        cdp = context.new_cdp_session(context.pages[0] if context.pages else context.new_page())
        for origin in sorted(origins):
            cdp.send("Storage.clearDataForOrigin", {"origin": origin, "storageTypes": "all"})
        left = sum(1 for c in context.cookies() if mine.match(c.get("domain", "")))
    except Exception as e:  # noqa: BLE001 - its text could hold a session value
        raise CliError("BROWSER_UNAVAILABLE", f"Chrome did not delete the login ({type(e).__name__})", "try again; `fsh site logout --all` deletes the whole profile") from None
    finally:
        context.close()
    if left:
        raise CliError("BROWSER_UNAVAILABLE", f"{left} cookies are still there", "try again; `fsh site logout --all` deletes the whole profile")
    return len(cookies)


def forget_all(profile: Path, keep: Sequence[str]) -> None:
    """Deletes the profile with every login, but not the files in `keep`, and only while nobody has it."""
    place = Profile(private_folder(profile))
    lock = take(place)
    try:
        for path in place.path.iterdir():
            if path.name == LOCK or path.name in keep:
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    finally:
        give_back(place, lock)
