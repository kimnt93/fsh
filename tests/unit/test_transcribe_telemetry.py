"""The ONNX runtime under faster-whisper reports nothing: the switch is set before it loads (FSH-04)."""

from __future__ import annotations

import subprocess
import sys

from tests.conftest import clean_env

STAND_IN = "import os\nseen = os.environ.get('ORT_DISABLE_TELEMETRY')\nclass WhisperModel:\n    def __init__(self, *a, **k): self.seen = seen\n"


def test_telemetry_is_off_before_the_runtime_loads(tmp_path):
    (tmp_path / "faster_whisper.py").write_text(STAND_IN, encoding="utf-8")
    env = clean_env(PYTHONPATH=str(tmp_path))
    env.pop("ORT_DISABLE_TELEMETRY", None)
    code = "from fsh.core import transcribe\nprint(transcribe.load_model().seen)"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env).stdout == "1\n"
