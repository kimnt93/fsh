"""Speech to text with local faster-whisper (the only model scripts run; ADR-002). Results are cached by audio hash. The library is an extra: without it
everything else works, and a recording is answered with the command that installs it."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from fsh.core import config
from fsh.core.output import CliError

INSTALL = "in a checkout: `uv sync --extra audio`; for the command alone: `uv tool install --reinstall-package fsh \"fsh[audio] @ git+https://github.com/lazyquant-org/fsh\"`"
LARGEST_AUDIO = 500 * 1024 * 1024  # about nine hours of a podcast
AUDIO_TYPES = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac", "audio/wav": ".wav", "audio/x-wav": ".wav",
               "audio/flac": ".flac", "audio/x-flac": ".flac", "audio/ogg": ".ogg", "audio/opus": ".opus", "application/ogg": ".ogg"}
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aac", ".wma"}
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv"}
_model_factory: Callable[[], Any] | None = None  # tests inject a fake model


def set_model_factory(f: Callable[[], Any] | None) -> None:
    global _model_factory
    _model_factory = f


def audio_dir() -> Path:
    return config.resolve_path(os.getenv("AUDIO_DOWNLOAD_DIR", "data/audio"))


def transcripts_dir() -> Path:
    return config.data_dir() / "transcripts"


def sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_url(x: str) -> bool:
    return bool(re.match(r"^https?://", x))


def download_audio(url: str) -> Path:
    """The audio file at this address, such as the enclosure of a podcast. The client asks its questions first; a page is refused before it is
    loaded. The name of the file comes from the address, never from the server."""
    from fsh.core import http
    folder = audio_dir()
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(url.encode()).hexdigest()[:20]
    if known := next((p for p in sorted(folder.glob(f"{name}.*"))), None):
        return known

    def ending(r: Any) -> str:
        kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
        path = Path(r.url.path).suffix.lower()
        if kind in AUDIO_TYPES:
            return AUDIO_TYPES[kind]
        if kind.startswith("audio/") or path in AUDIO_EXT and kind in ("", "application/octet-stream", "binary/octet-stream", "video/mp4"):
            return path if path in AUDIO_EXT else ".audio"
        raise CliError("UNSUPPORTED", f"{url[:200]} is {kind or 'of no known kind'}, not an audio file")

    with tempfile.NamedTemporaryFile(dir=folder, prefix="load-", delete=False) as f:
        part = Path(f.name)
        try:
            r = http.get(None, url, accept="audio/*, application/ogg, application/octet-stream;q=0.5", limit=LARGEST_AUDIO, seconds=1800, into=f, look=ending)
            f.close()
            return part.replace(folder / f"{name}{ending(r)}")
        finally:
            part.unlink(missing_ok=True)


def check_installed() -> None:
    """Asked before a recording is loaded, so that nothing is sent for one that cannot be read."""
    from importlib.util import find_spec
    if _model_factory is None and find_spec("faster_whisper") is None:
        raise CliError("UNSUPPORTED", "a recording needs the extra `audio`, which is not installed", INSTALL)


def load_model() -> Any:
    if _model_factory:
        return _model_factory()
    check_installed()
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"  # read when the ONNX runtime loads
    from faster_whisper import WhisperModel
    name = os.getenv("WHISPER_MODEL", "openai/whisper-large-v3-turbo")
    device = os.getenv("WHISPER_DEVICE", "auto")
    compute = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    return WhisperModel(name.replace("openai/whisper-", "") if name.startswith("openai/whisper-") and "turbo" not in name else name, device=device, compute_type=compute)


def transcribe(source: str, language: str = "auto", content_id: str | None = None) -> dict[str, Any]:
    """Transcribe a local file or a URL. Returns `{segments:[{start_sec,end_sec,text}], language, model, duration_sec, cached, audio_sha256}`."""
    if is_url(source):
        check_installed()
    path = download_audio(source) if is_url(source) else Path(source).expanduser()
    if not path.exists():
        raise CliError("NOT_FOUND", f"{source} does not exist")
    digest = sha_file(path)
    cache = transcripts_dir() / f"{digest[:16]}.json"
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        data["cached"] = True
        return data
    model = load_model()
    segments, info = model.transcribe(str(path), language=None if language == "auto" else language, vad_filter=True, word_timestamps=False)
    out = [{"start_sec": round(float(s.start), 2), "end_sec": round(float(s.end), 2), "text": s.text.strip()} for s in segments if s.text.strip()]
    data = {"segments": out, "language": getattr(info, "language", None), "model": os.getenv("WHISPER_MODEL", "openai/whisper-large-v3-turbo"),
            "duration_sec": round(float(getattr(info, "duration", out[-1]["end_sec"] if out else 0)), 1), "audio_sha256": digest, "content_id": content_id, "cached": False}
    transcripts_dir().mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def as_entries(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"start": s["start_sec"], "end": s["end_sec"], "text": s["text"]} for s in result["segments"]]
