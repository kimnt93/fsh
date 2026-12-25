"""What loads files through the client: audio, documents, repositories; and `fsh read`, the readers under one name."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest

from fsh.commands import read
from fsh.core import http, skill_install, sources, transcribe
from fsh.core.output import CliError

SOUND = b"ID3" + bytes(range(256)) * 40


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("FINSOCNET_ROOT", raising=False)
    monkeypatch.delenv("AUDIO_DOWNLOAD_DIR", raising=False)
    return tmp_path / "home"


def sound(kind: str = "audio/mpeg", **headers: str) -> httpx.Response:
    return httpx.Response(200, content=SOUND, headers={"content-type": kind, **headers})


# --- audio ------------------------------------------------------------------------------------------------

def test_an_enclosure_is_loaded_once_under_a_name_of_fsh(net, home):
    net.answer(lambda r: httpx.Response(302, headers={"location": "https://files.example/x/../..%2f..%2fevil.sh?a=1"}) if r.url.host == "show.example"
               else sound(**{"content-disposition": 'attachment; filename="../../evil.sh"'}))
    path = transcribe.download_audio("https://show.example/ep1.mp3")
    assert path.parent == transcribe.audio_dir() and path.suffix == ".mp3" and path.stem.isalnum() and path.read_bytes() == SOUND
    asked = len(net.urls)
    assert transcribe.download_audio("https://show.example/ep1.mp3") == path and len(net.urls) == asked
    assert [p.name for p in path.parent.iterdir()] == [path.name]


@pytest.mark.parametrize(("url", "kind", "ending"), [("https://a.example/x", "audio/x-m4a", ".m4a"), ("https://a.example/x.ogg", "application/octet-stream", ".ogg"), ("https://a.example/x.m4a?k=1", "video/mp4", ".m4a"),
                                                     ("https://a.example/x.opus", "", ".opus"), ("https://a.example/x.sh", "audio/strange", ".audio"), ("https://a.example/x.MP3", "Audio/MPEG; x=y", ".mp3")])
def test_what_counts_as_audio(net, home, url, kind, ending):
    net.answer(lambda r: sound(kind))
    assert transcribe.download_audio(url).suffix == ending


@pytest.mark.parametrize(("url", "kind"), [("https://video.example/watch/1", "text/html; charset=utf-8"), ("https://a.example/x.mp3", "text/html"), ("https://a.example/x.mp4", "video/mp4"), ("https://a.example/x", "application/octet-stream"),
                                           ("https://a.example/x", "application/json")])
def test_a_page_or_a_video_is_not_loaded(net, home, url, kind):
    net.answer(lambda r: sound(kind))
    e = pytest.raises(CliError, transcribe.download_audio, url).value
    assert e.code == "UNSUPPORTED" and "not an audio file" in e.message and e.hint is None  # and no other way is proposed
    assert list(transcribe.audio_dir().iterdir()) == []


def test_a_broken_download_leaves_nothing_behind(net, home, monkeypatch):
    monkeypatch.setattr(transcribe, "LARGEST_AUDIO", 1000)
    net.answer(lambda r: sound())
    with pytest.raises(CliError, match="larger than"):
        transcribe.download_audio("https://a.example/x.mp3")
    monkeypatch.setattr(transcribe, "LARGEST_AUDIO", 10**6)
    answers = iter([httpx.Response(503, content=b"half"), sound()])
    net.answer(lambda r: next(answers))
    assert transcribe.download_audio("https://a.example/x.mp3").read_bytes() == SOUND
    assert len(list(transcribe.audio_dir().iterdir())) == 1


def test_the_robots_txt_of_the_audio_host_counts(net, home):
    net.robots = lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /audio/")
    net.answer(lambda r: sound())
    assert pytest.raises(CliError, transcribe.download_audio, "https://a.example/audio/x.mp3").value.code == "URL_REFUSED" and net.pages == []


def test_a_document_is_loaded_into_a_file(net, home):
    from fsh.adapters import document
    net.answer(lambda r: httpx.Response(200, content=b"<p>" + b"A paragraph that is long enough to be kept. " * 3, headers={"content-type": "text/html"}))
    path = document.download("https://a.example/paper")
    assert path.suffix == ".html" and path.read_bytes().startswith(b"<p>A paragraph") and [p.name for p in path.parent.iterdir()] == [path.name]


# --- git --------------------------------------------------------------------------------------------------

def test_git_gets_only_an_address_that_passed_the_questions(net, home, tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(skill_install.subprocess, "run", lambda args, **how: ran.append((args, how["env"])) or subprocess.CompletedProcess(args, 0, "", ""))
    monkeypatch.setattr(http, "public_addresses", lambda host, port: [("93.184.216.34", port), ("2606:4700::1111", port)])
    for n in ("HTTPS_PROXY", "GITHUB_TOKEN", "GIT_ASKPASS", "GIT_SSL_NO_VERIFY", "GIT_CONFIG_COUNT"):
        monkeypatch.setenv(n, "planted")
    skill_install.clone("https://Code.example/a/b.git", tmp_path / "t" / "clone")
    (args, env), = ran
    assert net.urls == ["https://code.example/robots.txt"] and len(net.clock.waits) == 1  # the clone waited for its turn after robots.txt
    assert args[-2:] == ["https://code.example/a/b.git", str(tmp_path / "t" / "clone")] and args[-3] == "--"
    said = {args[i + 1] for i, a in enumerate(args) if a == "-c"}
    assert said == {"core.hooksPath=/dev/null", "http.followRedirects=false", "protocol.allow=never", "protocol.https.allow=always", "http.curloptResolve=code.example:443:93.184.216.34,2606:4700::1111"}
    assert "planted" not in str(env) and env["HOME"] == str(tmp_path / "t") and env["GIT_CONFIG_GLOBAL"] == "/dev/null"
    net.robots = lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /*/*.git/")
    for url in ("https://closed.example/a/b.git", "https://x.com/a/b.git", "https://10.0.0.5/a.git", "https://user:word@code.example/a.git", "ssh://code.example/a.git", "ext::sh -c id"):
        assert pytest.raises(CliError, skill_install.clone, url, tmp_path / "clone").value.code == "URL_REFUSED"
    assert len(ran) == 1


# --- fsh read ---------------------------------------------------------------------------------------------

def say(capsys, *argv: str) -> tuple[int, dict]:
    try:
        read.main(list(argv))
        code = 0
    except SystemExit as e:
        code = int(e.code or 0)
    return code, json.loads(capsys.readouterr().out)


def test_every_reader_has_an_entry_or_belongs_to_page():
    entries = sources.entries()
    open_ = {n for n, e in entries.items() if not e.own}
    assert open_ <= set(read.READERS) and set(read.READERS) - open_ == {"feed", "forum", "document"}


def test_read_answers_as_the_script_of_the_skill(net, repo, conn, capsys):
    item = (Path(__file__).resolve().parents[1] / "fixtures" / "hackernews" / "item.json").read_bytes()
    net.answer(lambda r: httpx.Response(200, content=item))
    code, out = say(capsys, "hackernews", "fetch", "8863")
    assert code == 0 and out["command"] == "hackernews.fetch" and out["data"]["content"]["id"] == "hn:8863"
    code, out = say(capsys, "page", "fetch", "https://x.com/somebody")
    assert (code, out["error"]["code"]) == (2, "URL_REFUSED")
    code, out = say(capsys, "x", "search", "words")
    assert (code, out["error"]["code"]) == (2, "USAGE") and "site with a warning" in out["error"]["message"]
    code, out = say(capsys, "nothing", "search", "words")
    assert code == 2 and "no open source" in out["error"]["message"]
    code, out = say(capsys, "hackernews", "fetch", "8863", "--ingest")
    assert (code, out["error"]["code"]) == (2, "RUN_REQUIRED")


def test_semantic_scholar_is_its_own_source(net, repo, capsys):
    net.answer(lambda r: httpx.Response(200, json={"data": []}))
    assert say(capsys, "semanticscholar", "search", "words")[0] == 0 and httpx.URL(net.pages[0]).host == "api.semanticscholar.org"
    assert say(capsys, "bluesky", "search", "words")[1]["error"]["code"] == "LOGIN_REQUIRED" and len(net.pages) == 1
