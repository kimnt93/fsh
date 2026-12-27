"""`fsh site import` as the owner types it: a terminal, an export with invented cookies, the real Firefox and the invented site (IMP-R1 to IMP-R4,
SES-R1, SES-R3)."""

from __future__ import annotations

import json
import os
import signal
import stat
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

import pytest

from fsh.browser import firefox
from fsh.commands import site as command
from fsh.core import sites
from fsh.core.output import CliError
from tests import fakesite
from tests.browser.conftest import invented
from tests.browser.search import forms, in_processes, places
from tests.browser.test_folder import holder, wait_until_gone
from tests.integration.terminal import Terminal, answer

SID = "PLANTED/login+7f3a9c=2mZ~4a"
OTHER = "PLANTED/bank+Lk81=pW3~0b"
PLANTED = {"login": SID, "bank": OTHER}
# The commands of a site, told where the invented site listens. Nothing in fsh can say this, so the test says it by code.
CODE = "import sys\nimport fsh.cli  # as in every command: it leaves SIGPIPE to the system\nfrom fsh.browser import guard\nguard.WEB = ('http', int(sys.argv.pop(1)))\nguard.QUIET = 0.2\nfrom fsh.commands.site import main\nmain(sys.argv[1:])"


@pytest.fixture
def home(user_home, monkeypatch) -> Path:
    from tests.browser.conftest import link_browser
    link_browser(user_home)
    monkeypatch.setenv("FSH_HOME", str(user_home / "data"))
    return user_home


@pytest.fixture
def web(net_site):
    net_site.sids = {SID}
    return net_site


def line(host: str = fakesite.HOST, name: str = "sid", value: str = SID, ends: float = 86400 * 90) -> str:
    return f"{host}\tFALSE\t/\tFALSE\t{int(time.time() + ends)}\t{name}\t{value}\n"


def export(home: Path, text: str) -> Path:
    path = home / "cookies.txt"
    path.write_text(text)
    path.chmod(0o600)
    return path


class Import(Terminal):
    """The conversation up to the point where the cookies are read."""

    def __init__(self, home: Path, web: fakesite.Site, *argv: str, account: str = "") -> None:
        super().__init__(home, str(web.port), "import", "invented", *argv, code=CODE, FSH_HOME=str(home / "data"))
        self.wait_for("to go on")
        self.before = termios.tcgetattr(self.ours)  # now: after the last answer that is typed, fsh makes the terminal silent at any moment
        self.type("invented\n")
        self.wait_for("Your account name")
        self.type(f"{account}\n")

    def result(self) -> dict:
        got = answer(self.end(90)[1])
        assert "PLANTED" not in self.text, "IMP-R3: a value was shown"
        return got


def bring(home: Path, web: fakesite.Site, text: str) -> dict:
    with Import(home, web, str(export(home, text))) as t:
        return t.result()


def known() -> tuple[str, sites.Login | None]:
    site = invented(steps=60)
    with sites.opened() as db:
        return sites.state(sites._row(db, "invented"), site)[0], sites.login(db, site)


def read_it() -> str:
    """What a session then sees on the front page."""
    from fsh.browser.reader import Reader
    r = Reader(invented(steps=60), 7, lambda record: record["id"])
    try:
        return r.call("open", {"address": "/"})
    finally:
        r.close()


def test_imp_r1_r3_an_import_from_a_file(home, web):
    """Only the cookies of the site; one request; the file is gone; the value stands nowhere outside the folder of the site."""
    path = export(home, line() + line("files." + fakesite.HOST, "part", "v") + line("bank.example", "b", OTHER) + line("not" + fakesite.HOST, "sid", OTHER) + line(name="old", ends=-5))
    with Import(home, web, str(path), account="Ana Example") as t:
        got = t.result()
        assert "Ana Example" in t.text and "deletes the file when the site accepts" in t.text and "Old bytes on the disk" in t.text
    assert got["ok"], got
    data = got["data"]
    assert (data["cookies_taken"], data["of_other_sites_left_out"], data["ended_already"], data["refused_by_the_browser"], data["signed_in"], data["file_deleted"]) == (2, 2, 1, 0, True, True)
    assert not path.exists() and web.at() == ["GET /"] and {h.sid for h in web.hits} == {SID}
    state, login = known()
    assert state == "on" and login.account == "Ana Example" and abs(login.until / 1000 - time.time() - 86400 * 90) < 600
    folder = firefox.site_folder(invented())
    assert places(home, PLANTED, leave_out=folder) == [] and in_processes(PLANTED) == []
    assert {p.split(": ")[1].split(",")[0] for p in places(folder, PLANTED)} == {"login"}, "the search does not find what is there, or a foreign cookie came along"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700 and not firefox.users(folder)
    with sites.opened() as db:
        assert sites.used(db, invented()) == 1  # the front page is a counted step
    said = read_it()
    assert "Post 1" in said and "PLANTED" not in said and {h.sid for h in web.hits} == {SID}


def test_the_search_finds_every_form(tmp_path):
    """Else "0 places" would say nothing."""
    for i, (name, coded) in enumerate(forms(SID).items()):
        (tmp_path / f"f{i}").write_bytes(b"\0before" + coded + b"after\xff")
        assert any(p.startswith(f"{tmp_path}/f{i}:") for p in places(tmp_path, PLANTED)), name
    os.symlink("/x/" + OTHER, tmp_path / "link")
    assert any(": bank," in p for p in places(tmp_path, PLANTED))


def test_imp_r4_a_login_that_the_site_refuses_changes_nothing(home, web):
    """IMP-R4: the older one is still there and works, the file stays, and the switch is as it was."""
    got = bring(home, web, line(value="PLANTED-wrong"))
    assert got["error"]["code"] == "LOGIN_REQUIRED" and "sign-in page" in got["error"]["message"] and "file is still there" in got["error"]["hint"]
    assert known() == ("off", None) and (home / "cookies.txt").exists() and not firefox.site_folder(invented()).exists()
    assert bring(home, web, line())["ok"]
    before = known()
    got = bring(home, web, line(value="PLANTED-wrong"))
    assert got["error"]["code"] == "LOGIN_REQUIRED" and known() == before and (home / "cookies.txt").exists()
    assert "Post 1" in read_it()
    with Import(home, web, str(home / "cookies.txt")) as t:
        assert not t.result()["ok"]
    folder = firefox.site_folder(invented())  # nobody has held it since
    assert places(home, {"wrong": "PLANTED-wrong"}, leave_out=home / "cookies.txt") == [] and not folder.with_name(folder.name + "~new").exists()


@pytest.mark.parametrize(("text", "code"), [(lambda: line(ends=-1), "LOGIN_REQUIRED"), (lambda: line("bank.example"), "LOGIN_REQUIRED"), (lambda: line(name="lang"), "LOGIN_REQUIRED"), (lambda: f"sid={SID}\n", "VALIDATION_ERROR"), (lambda: line().replace("\t", " "), "VALIDATION_ERROR")])
def test_an_export_without_a_living_login_sends_nothing(home, web, text, code):
    got = bring(home, web, text())
    assert got["error"]["code"] == code and web.connections == 0 and known() == ("off", None) and (home / "cookies.txt").exists()
    assert not firefox.site_folder(invented()).exists()


def test_a_stop_sign_stops_the_site_and_an_import_lifts_no_stop(home, web):
    web.pages["/"] = lambda hit: (429, {}, "slow down")
    got = bring(home, web, line())
    assert got["error"]["code"] == "SITE_STOPPED" and "429" in got["error"]["message"] and (home / "cookies.txt").exists()
    with sites.opened() as db:
        sites.turn_on(db, invented(steps=60))
    del web.pages["/"]
    web.forget()
    with Terminal(home, str(web.port), "import", "invented", str(home / "cookies.txt"), code=CODE, FSH_HOME=str(home / "data")) as t:
        got = answer(t.end()[1])
    assert got["error"]["code"] == "SITE_STOPPED" and "does not lift this" in got["error"]["message"] and web.hits == [] and known()[0] == "stopped"


def test_an_import_lifts_an_ended_login(home, web):
    assert bring(home, web, line())["ok"]
    with sites.opened() as db:
        sites.end_login(db, invented())
    with pytest.raises(CliError) as e:
        read_it()
    assert e.value.code == "LOGIN_EXPIRED" and bring(home, web, line())["ok"] and "Post 1" in read_it()


def test_ses_r3_an_import_waits_for_nobody_who_has_the_folder(home, web):
    p = holder(home, "path")
    try:
        got = bring(home, web, line())
        assert got["error"]["code"] == "SITE_BUSY" and web.hits == [] and (home / "cookies.txt").exists() and known() == ("off", None)
    finally:
        p.communicate(b"x", 40)


# --- the paste --------------------------------------------------------------------------------------------

MANY = [{"domain": fakesite.HOST, "name": f"c{i}", "value": f"{OTHER}{'x' * 200}"} for i in range(60)]
PASTE = json.dumps([*MANY, {"domain": fakesite.HOST, "name": "sid", "value": SID}])


@pytest.mark.parametrize("marks", ["bracketed", "plain"])
def test_ses_r1_a_paste_of_one_long_line(home, web, marks):
    """Longer than the 4,096 signs at which a terminal cuts a line, and nothing of it on the screen."""
    assert len(PASTE) > 3 * 4096 and "\n" not in PASTE
    with Import(home, web) as t:
        t.wait_for("\x1b[?2004h")
        assert termios.tcgetattr(t.ours)[3] & (termios.ICANON | termios.ECHO) == 0
        t.type(f"\x1b[200~{PASTE}\x1b[201~" if marks == "bracketed" else f"{PASTE}\x04")
        t.wait_for("\x1b[?2004l")
        got = t.result()
        assert termios.tcgetattr(t.ours) == t.before
    assert got["ok"] and got["data"]["cookies_taken"] == 61 and "file_deleted" not in got["data"], got
    assert places(home, PLANTED, leave_out=firefox.site_folder(invented())) == []


# The ids: a name of a test stands in the environment of its processes, where the test beside it looks for the value.
@pytest.mark.parametrize("keys", ["\x03", f"{PASTE[:9000]}\x03", f"\x1b[200~{PASTE[:9000]}", "\x04"], ids=["ctrl-c", "after a text", "in a paste", "nothing"])
def test_a_paste_that_is_left(home, web, keys):
    """Ctrl-C at any time, and a paste of nothing."""
    with Import(home, web) as t:
        t.wait_for("\x1b[?2004h")
        t.type(keys)
        if keys.startswith("\x1b"):
            time.sleep(0.2)  # the end of a paste never came
            t.type("\x03")
        got = t.result()
        assert termios.tcgetattr(t.ours) == t.before
    assert got["error"]["code"] == ("VALIDATION_ERROR" if keys == "\x04" else "USAGE") and web.connections == 0 and known() == ("off", None)
    assert places(home, PLANTED) == []


@pytest.mark.parametrize("before", ["", PASTE[:9000], f"\x1b[200~{PASTE[:9000]}"], ids=["before it", "after a text", "in a paste"])
def test_the_terminal_is_closed_in_the_middle_of_a_paste(home, web, before):
    """Nothing is stored, nothing goes out, and no process stays behind."""
    with Import(home, web) as t:
        t.wait_for("\x1b[?2004h")
        t.type(before)
        time.sleep(0.2)
        t.hang_up()
        t.end(30)
        assert "PLANTED" not in t.text
    assert web.connections == 0 and known() == ("off", None) and places(home, PLANTED) == []


# --- cut off ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["ctrl-c", "closed terminal", "SIGTERM", "SIGKILL"])
def test_an_import_that_is_cut_off_while_the_page_loads(home, web, how):
    """The older login stays whole, no Firefox stays behind, the file stays, and the next import works."""
    assert bring(home, web, line())["ok"]
    before, go = known(), threading.Event()
    web.pages["/"] = lambda hit: go.wait(60) and "late"
    web.sids.add("PLANTED-new")
    path = export(home, line(value="PLANTED-new"))
    web.forget()
    with Import(home, web, str(path)) as t:
        until = time.monotonic() + 60
        while not web.hits and time.monotonic() < until:
            t.hear(0.05)
        assert web.hits
        if how == "ctrl-c":
            t.type("\x03")
        elif how == "closed terminal":
            t.hang_up()
        else:
            os.kill(t.pid, getattr(signal, how))
        t.end(60, press=b"\x03" if how == "ctrl-c" else b"")
        assert "PLANTED" not in t.text
    go.set()
    folder = firefox.site_folder(invented())
    wait_until_gone(folder)
    del web.pages["/"]
    if how != "SIGKILL":
        assert known() == before and not folder.with_name(folder.name + "~new").exists()
    assert path.exists() and "Post 1" in read_it() and web.hits[-1].sid == SID
    assert bring(home, web, line(value="PLANTED-new"))["ok"] and "Post 1" in read_it() and web.hits[-1].sid == "PLANTED-new"


def test_a_browser_that_dies_ends_the_import_in_good_order(home, web):
    """Firefox and its driver are gone while fsh talks to them. That is an error with an answer: the older login is there, and nothing of the new one."""
    assert bring(home, web, line())["ok"]
    before, go, folder = known(), threading.Event(), firefox.site_folder(invented())
    web.pages["/"] = lambda hit: go.wait(60) and "late"
    web.sids.add("PLANTED-new")
    path = export(home, line(value="PLANTED-new"))
    web.forget()
    with Import(home, web, str(path)) as t:
        until = time.monotonic() + 60
        while not web.hits and time.monotonic() < until:
            t.hear(0.05)
        for pid in firefox.users(folder.with_name(folder.name + "~new")):
            os.kill(pid, signal.SIGKILL)
        got = t.result()
    go.set()
    assert got["ok"] is False and t.exit in (1, 3, 7), got
    assert known() == before and not folder.with_name(folder.name + "~new").exists() and path.exists()
    del web.pages["/"]
    assert "Post 1" in read_it()


# --- the file ---------------------------------------------------------------------------------------------

def test_only_a_file_of_the_user_is_read(tmp_path, monkeypatch):
    real = tmp_path / "real.txt"
    real.write_text("x")
    (tmp_path / "link").symlink_to(real)
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "folder").mkdir()
    for name, why in {"link": "it is a link", "pipe": "it is not a file", "folder": "it is not a file", "missing": "No such file"}.items():
        with pytest.raises(CliError, match=why):
            command.Export(tmp_path / name)
    with pytest.raises(CliError, match="it is not a file"):
        command.Export(Path("/dev/null"))
    monkeypatch.setattr(os, "geteuid", lambda: real.stat().st_uid + 1)
    with pytest.raises(CliError, match="another user"):
        command.Export(real)


def test_only_the_file_that_was_read_is_deleted(tmp_path):
    def change(path: Path, how: str) -> None:
        if how == "written":
            path.write_text("something longer")
        elif how in ("replaced", "a link in its place"):
            path.rename(tmp_path / "away")
            path.write_text("read") if how == "replaced" else path.symlink_to(tmp_path / "away")
        elif how == "gone":
            path.unlink()
        elif how == "a second name":
            os.link(path, tmp_path / "second")
    for n, how in enumerate(("nothing", "written", "replaced", "a link in its place", "gone", "a second name")):
        path = tmp_path / f"f{n}"
        path.write_text("read")
        if how == "a second name":
            change(path, how)
        e = command.Export(path)
        assert e.read() == b"read"
        if how != "a second name":
            change(path, how)
        said = e.delete()
        e.close()
        assert (said == "") == (how == "nothing") and os.path.lexists(path) == (how in ("written", "replaced", "a link in its place")), how
        for p in ("away", "second"):
            if os.path.lexists(tmp_path / p):
                os.unlink(tmp_path / p)


def test_a_pipe_brings_no_login(home, web):
    path = export(home, line())
    p = subprocess.run([sys.executable, "-m", "fsh.cli", "site", "import", "invented", str(path)], input="invented\n\n", capture_output=True, text=True, env={**os.environ, "HOME": str(home)})
    assert p.returncode == 2 and json.loads(p.stdout)["error"]["code"] == "USAGE" and SID in path.read_text() and web.connections == 0
    assert command.show_list().data["sites"][-1]["state"] == "off"
