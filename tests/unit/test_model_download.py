"""The embedding model comes from huggingface.co, once, and nothing about the user or the machine goes there."""

from __future__ import annotations

import hashlib
import subprocess
import sys

import httpx
import pytest

from fsh.core import embed
from fsh.core.output import CliError
from tests.conftest import clean_env

REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"
MODEL = b"the model" * 1000
SHA = hashlib.sha256(MODEL).hexdigest()


class Hub(httpx.MockTransport):
    def __init__(self, location: str = "https://cdn.hf.co/blob?signature=1", body: bytes = MODEL, missing: tuple[str, ...] = ("config.json",)) -> None:
        self.seen: list[httpx.Request] = []
        self.location, self.body, self.missing = location, body, missing
        super().__init__(self.answer)

    def answer(self, r: httpx.Request) -> httpx.Response:
        self.seen.append(r)
        if r.url.host != "huggingface.co":
            return httpx.Response(200, content=self.body)
        name = r.url.path.rsplit("/", 1)[1]
        if name in self.missing:
            return httpx.Response(404)
        if name.endswith(".onnx"):
            return httpx.Response(302, headers={"location": self.location, "x-repo-commit": "abc123", "x-linked-etag": f'"{SHA}"'})
        return httpx.Response(200, content=b"{}", headers={"x-repo-commit": "abc123"})


@pytest.fixture
def encoder(monkeypatch, tmp_path):
    """`_load_encoder` with the real list of models and a fake network; the model itself is not opened."""
    import fastembed
    opened: list[dict] = []

    class Model(fastembed.TextEmbedding):
        def __init__(self, **kw):
            opened.append(kw)
            if "specific_model_path" not in kw:
                raise ValueError("Could not load model from any source")

    monkeypatch.setattr(fastembed, "TextEmbedding", Model)

    def load(hub: httpx.MockTransport, model: str = "BAAI/bge-small-en-v1.5"):
        monkeypatch.setattr(embed, "TRANSPORT", hub)
        embed._load_encoder(model, str(tmp_path / "models"))
        return opened
    return load


def test_it_asks_huggingface_for_the_files_once_and_sends_no_login(encoder, tmp_path, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "hf_secret")
    monkeypatch.setenv("HF_ENDPOINT", "https://mirror.example")
    hub = Hub()
    opened = encoder(hub)
    folder = tmp_path / "models" / "Qdrant--bge-small-en-v1.5-onnx-Q"
    assert opened[-1]["specific_model_path"] == str(folder) and opened[-1]["local_files_only"] is True
    assert (folder / "model_optimized.onnx").read_bytes() == MODEL and (folder / "tokenizer.json").exists() and not (folder / "config.json").exists()
    assert {r.url.host for r in hub.seen} == {"huggingface.co", "cdn.hf.co"}
    for r in hub.seen:
        assert r.method == "GET" and r.read() == b"" and r.headers["user-agent"] == "fsh"
        assert set(r.headers) <= {"host", "accept", "accept-encoding", "connection", "user-agent"}, "a header that says more than needed"
    paths = [r.url.path for r in hub.seen if r.url.host == "huggingface.co"]
    assert paths[0] == f"/{REPO}/resolve/main/model_optimized.onnx" and all(p.startswith(f"/{REPO}/resolve/abc123/") for p in paths[1:])  # all of one revision
    hub.seen.clear()
    encoder(hub)
    assert hub.seen == []  # stored: no connection


@pytest.mark.parametrize("location", ["https://elsewhere.example/x", "http://cdn.hf.co/x", "https://hf.co.elsewhere.example/x", "https://evilhf.co/x"])
def test_no_redirect_to_another_host(encoder, tmp_path, location):
    hub = Hub(location)
    with pytest.raises(CliError, match="refused to follow"):
        encoder(hub)
    assert {r.url.host for r in hub.seen} == {"huggingface.co"} and list((tmp_path / "models").iterdir()) == []


@pytest.mark.parametrize("hub", [Hub(body=MODEL[:-1]), Hub(missing=("tokenizer.json",))])
def test_a_broken_download_leaves_nothing_behind_and_the_next_one_works(encoder, tmp_path, hub):
    with pytest.raises(CliError) as e:
        encoder(hub)
    assert e.value.code == "UNSUPPORTED" and list((tmp_path / "models").iterdir()) == []
    assert encoder(Hub())[-1]["specific_model_path"]


def test_a_model_that_is_not_on_huggingface_is_refused(encoder):
    hub = Hub()
    with pytest.raises(CliError, match="huggingface.co"):
        encoder(hub, "some/other-model")
    assert hub.seen == []


def test_a_model_stored_by_fastembed_is_used_and_one_that_is_not_whole_is_fetched(encoder, tmp_path):
    (tmp_path / "models" / f"models--{REPO.replace('/', '--')}").mkdir(parents=True)
    opened = encoder(Hub())
    assert "specific_model_path" not in opened[0] and opened[0]["local_files_only"] is True and "specific_model_path" in opened[1]


def test_the_runtime_of_the_model_sends_no_usage_data(tmp_path):
    """onnxruntime 1.31 writes a number of this machine and events for Microsoft into the user's cache as soon as it is loaded."""
    code = "from fsh.core import embed\ntry:\n    embed._load_encoder('no/such-model', 'x')\nexcept Exception as e:\n    print(e)\nimport onnxruntime"
    env = {k: v for k, v in clean_env(HOME=str(tmp_path)).items() if k not in ("ORT_DISABLE_TELEMETRY", "XDG_CACHE_HOME")}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env)
    assert "no/such-model" in out.stdout and not list(tmp_path.rglob("*onnxruntime*"))


@pytest.mark.live
def test_the_real_model_is_fetched_and_embeds(tmp_path):
    v = embed.Vectors("fastembed", embed.DEFAULT_MODEL, str(tmp_path / "models"))
    m = v.embed(["sell a third after three days", "partial profit after a few days", "the central bank raised rates"])
    assert m.shape == (3, 384) and m[0] @ m[1] > m[0] @ m[2]
