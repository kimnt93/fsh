"""For the tests of the browser: a stand-in for Chrome, a private computer in a temporary folder, a local page, and the search for session
values. No test opens a real site or uses a value that is not invented here."""

from __future__ import annotations

import base64
import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, quote_plus

from fsh.browser import chrome

ROOT = Path(__file__).resolve().parents[2]
PLANTED = {"cookie": "FSHCANARY/cookie+7Qx2=9mZ~4a", "token": "FSHCANARY/token+Lk81=pW3~0b", "session": "FSHCANARY/session+vT5n=eR6~2c"}

# Behaves as Chrome does towards fsh: it says in the profile that it has opened it, writes the session there, and ends when it is closed.
# It also does what a careless program would do: it prints the session. `PLAN` steers it: files of the test, named by its first line.
STAND_IN = '''#!{python}
import json, os, signal, socket, sys, time
from pathlib import Path
plan = Path({plan!r})
profile = Path(next(a for a in sys.argv if a.startswith("--user-data-dir=")).split("=", 1)[1])
parent = os.getppid()
read = lambda pid, what: Path("/proc", str(pid), what).read_bytes().decode().split("\\0")[:-1]
said = {{"pid": os.getpid(), "args": read(os.getpid(), "cmdline")[2:], "env": dict(e.split("=", 1) for e in read(os.getpid(), "environ")),
         "parent_args": read(parent, "cmdline"), "parent_env": dict(e.split("=", 1) for e in read(parent, "environ") if "=" in e),
         "session": os.getsid(0) == os.getpid(), "umask": os.umask(0o077)}}
(plan / f"chrome-{{os.getpid()}}.part").write_text(json.dumps(said))
os.rename(plan / f"chrome-{{os.getpid()}}.part", plan / f"chrome-{{os.getpid()}}.json")
if (plan / "ends-at-once").exists():
    sys.exit(int((plan / "ends-at-once").read_text()))
lock = profile / "SingletonLock"
try:
    os.symlink(f"{{socket.gethostname()}}-{{os.getpid()}}", lock)
except FileExistsError:
    sys.exit(0)  # as Chrome: another one has the profile and takes the address
session = (plan / "session").read_text() if (plan / "session").exists() else ""
(profile / "Default").mkdir(exist_ok=True)
(profile / "Default/Cookies").write_text(session)
print(session, flush=True)
print(session, file=sys.stderr, flush=True)
while not (plan / "close").exists():
    time.sleep(0.02)
os.unlink(lock)
'''


def until(what: Callable[[], object], seconds: float = 30, why: str = "") -> object:
    end = time.monotonic() + seconds
    while not (got := what()):
        if time.monotonic() > end:
            raise AssertionError(f"not within {seconds} s: {why or what}")
        time.sleep(0.03)
    return got


class Computer:
    """A home folder, a temporary folder and a Chrome of their own, all below one folder."""

    def __init__(self, folder: Path, program: str | None = None) -> None:
        self.folder, self.home, self.tmp, self.plan = folder, folder / "home", folder / "tmp", folder / "plan"
        for d in (self.home, self.tmp, self.plan):
            d.mkdir(parents=True)
        self.profile = self.home / ".local/state/fsh/browser"
        self.data = self.home / ".local/share/fsh"
        self.chrome = program or str(self._stand_in())
        self.started: list[subprocess.Popen] = []
        self.more: dict[str, str] = {}

    def _stand_in(self) -> Path:
        path = self.plan / "stand-in"
        path.write_text(STAND_IN.format(python=sys.executable, plan=str(self.plan)))
        path.chmod(0o755)
        return path

    def env(self, **more: str) -> dict[str, str]:
        return {"HOME": str(self.home), "TMPDIR": str(self.tmp), "PATH": f"{Path(sys.executable).parent}:/usr/bin:/bin", "LANG": "C.UTF-8", "DISPLAY": ":99", "FSH_HOME": str(self.data),
                "FINSOCNET_ROOT": "", "FINSOCNET_HOME": "", "KNOWLEDGE_DB_PATH": "", "FSH_DB": "", "BROWSER_PROFILE_DIR": "", "FSH_EMBED_PROVIDER": "hashing", "PYTHONPATH": f"{ROOT}:{ROOT / 'tests/guard'}", "FSH_TEST_GUARD": os.environ.get("FSH_TEST_GUARD", ""), **self.more, **more}

    def python(self, code: str, **env: str) -> subprocess.Popen[str]:
        """Python that sees this computer; `chrome` and `window` are imported, and the installed browser is the one of this computer."""
        head = f"import sys, time, os\nfrom fsh.browser import chrome, window\nchrome.PROGRAMS = (chrome.Program('Test Chrome', {self.chrome!r}),)\n"
        p = subprocess.Popen([sys.executable, "-c", head + code], env=self.env(**env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.started.append(p)
        return p

    def chromes(self) -> list[dict]:
        return [json.loads(p.read_text()) for p in sorted(self.plan.glob("chrome-*.json"), key=lambda p: p.stat().st_mtime_ns)]

    def close_window(self) -> None:
        (self.plan / "close").touch()

    def clean(self) -> None:
        """Ends what the test started, by process id: also a Chrome that outlived its command."""
        self.close_window()
        for p in self.started:
            if p.poll() is None:
                p.kill()
            p.communicate()
        for browser in chrome.Profile(self.profile).browsers():
            try:
                os.kill(browser.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


@contextmanager
def computer(folder: Path, program: str | None = None) -> Iterator[Computer]:
    c = Computer(folder, program)
    try:
        yield c
    finally:
        c.clean()


# --- the search ---------------------------------------------------------------------------------------------

def forms(value: str) -> dict[str, bytes]:
    """The ways in which a value can stand in a file. Base64 has three, by its place in what was encoded: only the inner part is searched."""
    raw = value.encode()
    out = {"plain": raw, "URL-encoded": quote(value, safe="").encode(), "URL-encoded, small letters": quote(value, safe="").replace("%2F", "%2f").replace("%2B", "%2b").replace("%3D", "%3d").encode(),
           "URL-encoded, slashes kept": quote(value).encode(), "form": quote_plus(value).encode(), "UTF-16 LE": value.encode("utf-16-le"), "UTF-16 BE": value.encode("utf-16-be"), "JSON": json.dumps(value)[1:-1].replace("/", "\\/").encode()}
    for name, text in (("base64", raw), ("base64 of UTF-16", value.encode("utf-16-le"))):
        for shift in range(3):
            coded = base64.b64encode(b"\0" * shift + text)
            inner = coded[(0, 2, 3)[shift]:len(coded) - (4 if coded.endswith(b"=") else 0)]
            out[f"{name}, place {shift}"] = inner
            out[f"{name}, place {shift}, for URLs"] = inner.replace(b"+", b"-").replace(b"/", b"_")
    return out


def places(where: Path, values: dict[str, str], leave_out: Path | None = None) -> list[str]:
    """Every file, name of a file and target of a link below `where` that holds one of the values, in any of their forms."""
    looked_for = [(name, form, coded) for name, value in values.items() for form, coded in forms(value).items()]
    found = []
    for folder, folders, files in os.walk(where):
        if leave_out and Path(folder) == leave_out:
            folders.clear()
            continue
        for name in [*folders, *files]:
            path = Path(folder, name)
            if leave_out and path == leave_out:
                continue
            what = os.fsencode(name) + (b"\0" + os.fsencode(os.readlink(path)) if path.is_symlink() else b"")
            if path.is_file() and not path.is_symlink():
                what += b"\0" + path.read_bytes()
            found += [f"{path}: {value}, {form}" for value, form, coded in looked_for if coded in what]
    return found


def in_processes(values: dict[str, str]) -> list[str]:
    """What other users can read of this computer's processes, and the settings of the processes of this user."""
    looked_for = [(name, form, coded) for name, value in values.items() for form, coded in forms(value).items()]
    found = []
    for pid in (n for n in os.listdir("/proc") if n.isdigit()):
        for what in ("cmdline", "environ"):
            try:
                text = Path("/proc", pid, what).read_bytes()
            except OSError:
                continue
            found += [f"process {pid}, {what}: {value}, {form}" for value, form, coded in looked_for if coded in text]
    return found


# --- a page on 127.0.0.1 ---------------------------------------------------------------------------------------

LOGIN = """<!doctype html><title>Login</title><h1>Welcome</h1><script src="/session.js"></script>
<script>
  const db = indexedDB.open("app", 1);
  db.onupgradeneeded = () => db.result.createObjectStore("s");
  db.onsuccess = () => { const t = db.result.transaction("s", "readwrite"); t.objectStore("s").put(SESSION, "session"); t.oncomplete = () => fetch("/ready"); };
  localStorage.setItem("token", TOKEN);
  setInterval(async () => { if ((await (await fetch("/close")).text()) === "yes") window.close(); }, 200);
</script>"""


class Site:
    """An invented site with a login. It notes the requests it got; its page closes itself when `close` is set."""

    def __init__(self) -> None:
        site = self
        self.requests: list[tuple[str, str]] = []
        self.ready, self.close = threading.Event(), threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                site.requests.append((self.path, self.headers.get("Cookie") or ""))
                body, kind, more = LOGIN, "text/html", {}
                if self.path == "/session.js":
                    body, kind = f"const TOKEN = {json.dumps(PLANTED['token'])}, SESSION = {json.dumps(PLANTED['session'])}, COOKIE = {json.dumps(PLANTED['cookie'])};", "text/javascript"
                    more = {"Cache-Control": "max-age=86400"}
                elif self.path == "/ready":
                    site.ready.set()
                    body = ""
                elif self.path == "/close":
                    body = "yes" if site.close.is_set() else "no"
                elif self.path in ("/home", "/favicon.ico"):  # Chrome asks for the icon by itself, also after a log-out: no new cookie for that
                    body = "<!doctype html><title>Home</title><p>Hello again</p>"
                else:
                    more = {"Set-Cookie": f"sid={PLANTED['cookie']}; Max-Age=86400; Path=/; HttpOnly"}
                data = body.encode()
                self.send_response(200)
                for name, value in {"Content-Type": kind, "Content-Length": str(len(data)), **more}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self) -> Site:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.server.shutdown()
        self.server.server_close()
