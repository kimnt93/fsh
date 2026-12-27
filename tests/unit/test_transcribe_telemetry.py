"""Speech to text is an extra. The ONNX runtime under it reports nothing: the switch is set before it loads (FSH-04)."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from importlib import util
from pathlib import Path

import pytest

from fsh.core import transcribe
from fsh.core.output import CliError
from tests.conftest import clean_env

ROOT = Path(__file__).resolve().parents[2]

STAND_IN = "import os\nseen = os.environ.get('ORT_DISABLE_TELEMETRY')\nclass WhisperModel:\n    def __init__(self, *a, **k): self.seen = seen\n"


def test_telemetry_is_off_before_the_runtime_loads(tmp_path):
    (tmp_path / "faster_whisper.py").write_text(STAND_IN, encoding="utf-8")
    env = clean_env(PYTHONPATH=str(tmp_path))
    env.pop("ORT_DISABLE_TELEMETRY", None)
    code = "from fsh.core import transcribe\nprint(transcribe.load_model().seen)"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env).stdout == "1\n"


@pytest.mark.parametrize("what", ["https://show.example/ep1.mp3", "a file"])
def test_without_the_extra_a_recording_answers_with_the_command_that_installs_it(tmp_path, monkeypatch, what):
    """Before anything is sent: the guard of the tests would refuse the request, and the answer would be another one."""
    from fsh.adapters import document
    real = util.find_spec
    monkeypatch.setattr(util, "find_spec", lambda name, *a: None if name == "faster_whisper" else real(name, *a))
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "home"))
    if what == "a file":
        (tmp_path / "talk.wav").write_bytes(b"RIFF....sound")
        what = str(tmp_path / "talk.wav")
        assert pytest.raises(CliError, document.read_file, Path(what)).value.hint == transcribe.INSTALL
    e = pytest.raises(CliError, transcribe.transcribe, what).value
    assert e.code == "UNSUPPORTED" and "`audio`" in e.message and "uv sync --extra audio" in e.hint and "fsh[audio]" in e.hint


def test_the_command_that_is_named_installs_the_library():
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["optional-dependencies"]
    assert any(d.startswith("faster-whisper") for d in extras["audio"])


def test_an_install_without_extras_has_no_speech_to_text():
    """Followed through the lock file, for every Python and every system: neither the library nor what only it needs."""
    lock = {}
    for p in tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))["package"]:
        lock.setdefault(p["name"], []).append(p)
    seen, todo = set(), [("fsh", "")]
    while todo:
        name, extra = todo.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        for p in lock[name]:
            for d in p.get("optional-dependencies", {}).get(extra, []) if extra else p.get("dependencies", []):
                todo += [(d["name"], ""), *((d["name"], e) for e in d.get("extra", []))]
    names = {n for n, _ in seen}
    assert {"fastembed", "onnxruntime", "feedparser", "pypdf"} <= names
    assert not names & {"faster-whisper", "ctranslate2", "av", "ocrmypdf", "img2pdf", "fpdf2"}


def test_every_module_of_fsh_loads_without_the_extra():
    """No module needs the library before a recording is read."""
    code = """import importlib, pkgutil, sys
class No:
    def find_spec(self, name, path=None, target=None):
        if name.partition('.')[0] in ('faster_whisper', 'ctranslate2', 'av'): raise ImportError(name)
sys.meta_path.insert(0, No())
import fsh
names = [m.name for m in pkgutil.walk_packages(fsh.__path__, 'fsh.') if not m.name.startswith('fsh._bundle')]
for n in names: importlib.import_module(n)
print(len(names))"""
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=clean_env())
    assert r.returncode == 0 and int(r.stdout) > 50, r.stderr
