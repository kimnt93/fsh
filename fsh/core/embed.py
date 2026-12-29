"""Semantic search over the knowledge base (specs/10-semantic-search.md, ADR-009 supersedes the embedding part of ADR-001).

Vectors are float32 BLOBs in the `embeddings` table (one row per kind/ref/model) and are scored by brute force with numpy: the
corpus is cards, not billions of chunks. Scripts never call an LLM: the embedding model is a local ONNX encoder (fastembed), and
translation into English is done in a locked session before anything is embedded.

`Vectors` holds the model and the vectors of one process. It loads nothing before it is used, and then only what changed since:
each write of a vector has a number (`embeddings.seq`, `vector_log`, migration 008). The commands load this file only when they search by
meaning (`fsh/commands/_late.py`), and it loads yaml, httpx and fastembed only where they are used.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Collection, Iterable, Iterator, NamedTuple, Sequence
from urllib.parse import urljoin, urlsplit

import numpy as np

from fsh.core import config, fts, outside
from fsh.core.db import Connection, Cursor, dumps, has, loads, transaction
from fsh.core.db import moved as moved_by_others
from fsh.core.output import CliError

if TYPE_CHECKING:
    import httpx

KINDS = ("card", "segment", "person", "skill")
HASH_DIM = 512
DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_CACHE = "data/models"
THREADS = 4  # of the model: more make a single query no faster, and slow down everything else on a busy machine
BLOCK = 4096  # vectors per block: a change copies one block, not the whole matrix


# --- settings ---------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _file_settings() -> dict[str, Any]:
    import yaml
    p = config.repo_root() / "config" / "embedding.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


def settings() -> dict[str, Any]:
    s = dict(_file_settings())
    s["provider"] = config.setting("EMBED_PROVIDER", s.get("provider", "fastembed"))
    s["model"] = config.setting("EMBED_MODEL", s.get("model", DEFAULT_MODEL))
    s["cache_dir"] = s.get("cache_dir") or DEFAULT_CACHE
    s.setdefault("batch_size", 32)
    s.setdefault("max_chars", 2000)
    s.setdefault("query_prefix", "")
    s.setdefault("doc_prefix", "")
    return s


# --- the model: stored in the cache folder, or fetched once from huggingface.co ---------------------------------------

HUB = "https://huggingface.co"
HUB_HOSTS = (".huggingface.co", ".hf.co")  # where it redirects to for the large files
MODEL_FILES = ("config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json")
TRANSPORT: httpx.BaseTransport | None = None  # tests put a fake network here


def _is_hub(url: str) -> bool:
    u = urlsplit(url)
    return u.scheme == "https" and (u.hostname == urlsplit(HUB).hostname or (u.hostname or "").endswith(HUB_HOSTS))


def _download(client: httpx.Client, url: str, dest: Path) -> str | None:
    """One file, following redirects only to hosts of the hub. Returns the revision it belongs to; raises ValueError when it is not whole."""
    revision = sha256 = None
    for _ in range(5):
        if not _is_hub(url):
            raise ValueError(f"refused to follow a redirect to {urlsplit(url).hostname}")
        with client.stream("GET", url) as r:
            revision = revision or r.headers.get("x-repo-commit")
            sha256 = sha256 or r.headers.get("x-linked-etag", "").strip('"')
            if r.is_redirect:
                url = urljoin(url, r.headers["location"])
                continue
            r.raise_for_status()
            digest = hashlib.sha256()
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("wb") as f:
                for part in r.iter_bytes():
                    digest.update(part)
                    f.write(part)
        if re.fullmatch(r"[0-9a-f]{64}", sha256 or "") and digest.hexdigest() != sha256:
            raise ValueError(f"{dest.name} arrived damaged")
        return revision
    raise ValueError("too many redirects")


def _fetch_model(repo: str, files: Sequence[str], optional: Collection[str], dest: Path) -> None:
    """The model's files into `dest`, which appears only when all are there. The requests name the model and nothing else: no stored
    login, no cookie, no usage data (huggingface_hub would add the libraries and the agent program in use, so it is not used here)."""
    import shutil
    import tempfile

    import httpx
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = Path(tempfile.mkdtemp(prefix=f".{dest.name}-", dir=dest.parent))
    try:
        with httpx.Client(headers={"user-agent": "fsh"}, timeout=60.0, follow_redirects=False, transport=TRANSPORT) as client:
            revision = "main"
            for name in files:
                try:
                    revision = _download(client, f"{HUB}/{repo}/resolve/{revision}/{name}", part / name) or revision
                except httpx.HTTPStatusError as e:
                    if e.response.status_code != 404 or name not in optional:
                        raise
        try:
            part.rename(dest)
        except OSError:  # another process was first
            if not dest.is_dir():
                raise
    finally:
        shutil.rmtree(part, ignore_errors=True)


def _load_encoder(model: str, cache_dir: str) -> Any:
    # onnxruntime from 1.31 on sends the processor, the system and a number of this machine to Microsoft; it reads this when it is loaded
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    try:
        import onnxruntime
        onnxruntime.disable_telemetry_events()
        from fastembed import TextEmbedding
    except ImportError as e:  # pragma: no cover - dependency is declared
        raise CliError("UNSUPPORTED", "fastembed is not installed", "run `uv sync`, or set FSH_EMBED_PROVIDER=hashing") from e
    info = next((m for m in TextEmbedding.list_supported_models() if m["model"].lower() == model.lower()), None)
    repo = info["sources"].get("hf") if info else None
    if not info or not repo:
        raise CliError("UNSUPPORTED", f"embedding model {model} is not one that fastembed can load from huggingface.co", "pick another model in config/embedding.yaml")
    cache = config.resolve_path(cache_dir)
    own = cache / repo.replace("/", "--")
    try:
        if not own.is_dir() and (cache / f"models--{repo.replace('/', '--')}").is_dir():  # stored by fastembed itself, before this code
            try:
                return TextEmbedding(model_name=model, cache_dir=str(cache), threads=THREADS, local_files_only=True)
            except Exception:  # noqa: BLE001 - not whole: fetch it
                pass
        if not own.is_dir():
            _fetch_model(repo, [info["model_file"], *info["additional_files"], *MODEL_FILES], ("config.json", "special_tokens_map.json"), own)
        return TextEmbedding(model_name=model, cache_dir=str(cache), threads=THREADS, specific_model_path=str(own), local_files_only=True)
    except Exception as e:  # noqa: BLE001 - download/ONNX errors
        raise CliError("UNSUPPORTED", f"cannot load embedding model {model}: {(str(e).splitlines() or [type(e).__name__])[0][:200]}",
                       "check network and disk space, pick a smaller model in config/embedding.yaml, or set FSH_EMBED_PROVIDER=hashing") from e


_TOKEN = re.compile(r"[a-z0-9_]+")


def _hash_vec(text: str) -> np.ndarray:
    """Signed feature hashing over unigrams and bigrams: deterministic, offline, no model download."""
    v = np.zeros(HASH_DIM, dtype=np.float32)
    toks = _TOKEN.findall(text.lower().replace("_", " "))
    grams = toks + [f"{a} {b}" for a, b in zip(toks, toks[1:])]
    for g in grams:
        h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big")
        v[h % HASH_DIM] += 1.0 if (h >> 63) & 1 else -1.0
    return v


def _normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return (m / n).astype(np.float32)


# --- the English text that gets embedded ---------------------------------------------------------------------------

def _nat(term: str) -> str:
    return term.replace("_", " ")


def card_text(card: dict[str, Any]) -> str:
    """Canonical English form of a card: subject, claim, conditions, aliases, terms in words."""
    parts = [card.get("subject") or "", card.get("claim") or ""]
    if card.get("conditions"):
        parts.append("Conditions: " + "; ".join(card["conditions"]))
    if card.get("aliases"):
        parts.append("Also said as: " + "; ".join(card["aliases"]))
    if card.get("terms"):
        parts.append("Topics: " + ", ".join(_nat(t) for t in card["terms"]))
    return ". ".join(p.strip().rstrip(".") for p in parts if p and p.strip())


def query_text(query_card: dict[str, Any]) -> str:
    """The English knowledge query (a Query Card) as one string."""
    parts = [query_card.get("subject") or ""]
    if query_card.get("aliases"):
        parts.append("Also said as: " + "; ".join(query_card["aliases"]))
    if query_card.get("terms"):
        parts.append("Topics: " + ", ".join(_nat(t) for t in query_card["terms"]))
    return ". ".join(p.strip().rstrip(".") for p in parts if p and p.strip())


def _h(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _texts(conn: Connection, kind: str, refs: Sequence[str] | None = None) -> Iterator[tuple[str, str]]:
    """(ref, English text) of every row of `kind` that is to have a vector; `refs`: only of these."""
    def among(column: str, values: Iterable[Any]) -> tuple[str, list[str]]:
        return (f" AND {column} IN (SELECT value FROM json_each(?))", [dumps(sorted(set(values)))]) if refs is not None else ("", [])

    if kind == "card":
        only, args = among("id", map(int, refs or ()))
        for r in conn.execute("SELECT id, subject, claim, conditions_json, aliases_json, terms_json FROM knowledge_cards "
                              f"WHERE status = 'active'{only} ORDER BY id", args):
            yield str(r[0]), card_text({"subject": r[1], "claim": r[2], "conditions": loads(r[3], []), "aliases": loads(r[4], []), "terms": loads(r[5], [])})
    elif kind == "segment":
        # English only: the segment's translation, or its own text when the agent set the content's language to English.
        from fsh.core import translate
        only, args = among("s.content_id", (r.rpartition("#")[0] for r in refs or ()))
        wanted = None if refs is None else set(refs)
        for r in conn.execute(f"""SELECT s.content_id, s.seq, s.text, c.language, t.text_en FROM content_segments s
               JOIN contents c ON c.id = s.content_id LEFT JOIN segment_translations t ON t.content_id = s.content_id AND t.seq = s.seq
               WHERE c.process_status != 'skipped_duplicate'{only} ORDER BY s.content_id, s.seq""", args):
            ref, text = f"{r[0]}#{r[1]}", r[4] or (r[2] if translate.is_english_tag(r[3]) else None)
            if text and (wanted is None or ref in wanted):
                yield ref, text
    elif kind == "person":
        # name and the agent-written profile fields (English by contract); the free-text bio is in any language, so it is not embedded
        only, args = among("id", refs or ())
        for r in conn.execute("SELECT id, canonical_name, moniker, trading_style, primary_markets FROM persons "
                              f"WHERE status = 'active'{only} ORDER BY id", args):
            yield r[0], ". ".join(x for x in tuple(r)[1:] if x)
    elif kind == "skill":
        only, args = among("id", map(int, refs or ()))
        for r in conn.execute(f"SELECT id, title, summary, content_markdown FROM person_skills WHERE 1 = 1{only} ORDER BY id", args):
            yield str(r[0]), ". ".join(x for x in (r[1], r[2] or "", (r[3] or "")[:1500]) if x)


# --- the stored vectors ------------------------------------------------------------------------------------------------

# For an agent (LCK-R2): the refs whose vector was made of nothing that it does not see.
OPEN = {"person": "SELECT s.id FROM persons s JOIN main.persons m ON m.id = s.id WHERE s.canonical_name = m.canonical_name AND s.moniker IS m.moniker AND s.id",
        "skill": "SELECT CAST(id AS TEXT) FROM person_skills WHERE with_words = 0 AND CAST(id AS TEXT)"}


def _seen_by_an_agent(conn: Connection, kind: str, near: Callable[[str, int], list[tuple[float, str]]], limit: int) -> list[tuple[float, str]]:
    asked = limit
    while True:
        there = near(kind, asked)
        seen = {r[0] for r in conn.execute(f"{OPEN[kind]} IN (SELECT value FROM json_each(?))", (dumps([ref for _, ref in there]),))}
        found = [x for x in there if x[1] in seen]
        if len(found) >= limit or len(there) < asked:
            return found[:limit]
        asked *= 4


LIVE = "length(vector) > 0"  # a row that is no longer active stays, with an empty vector


def _has_counter(conn: Connection) -> bool:
    """False before migration 008."""
    return has(conn, "vector_log")


def _plan(conn: Connection, kind: str, model: str) -> tuple[list[str], list[str]]:
    """The refs without an up-to-date vector, and those whose vector must go because they are no longer active."""
    have = {r[0]: r[1] for r in conn.execute(f"SELECT ref, text_hash FROM embeddings WHERE kind = ? AND model = ? AND {LIVE}", (kind, model))}
    todo = [ref for ref, text in _texts(conn, kind) if have.pop(ref, None) != _h(text)]
    return todo, _inactive(conn, kind, list(have))


def _inactive(conn: Connection, kind: str, refs: list[str]) -> list[str]:
    active = {ref for ref, _ in _texts(conn, kind, refs)} if refs else set()
    return [r for r in refs if r not in active]


def drop_vector(conn: Connection, kind: str, ref: str) -> None:
    """The row is no longer active: empty its vectors, of every model, inside the caller's transaction."""
    conn.execute(f"UPDATE embeddings SET vector = x'', text_hash = '' WHERE kind = ? AND ref = ? AND {LIVE}", (kind, ref))


@contextmanager
def _one_view(conn: Connection) -> Iterator[None]:
    """All reads inside see the same state of the database."""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN")
    try:
        yield
    finally:
        conn.execute("COMMIT")


def _dot(m: np.ndarray, q: np.ndarray) -> np.ndarray:
    """`m @ q` in this thread. BLAS would share each block among all processors, and on a busy machine wait ten times as long for them."""
    return np.einsum("ij,j->i", m, q)


class _Loaded(NamedTuple):
    """The vectors of one kind up to number `last`. Never changed after it was made, so any thread may read it: a change makes new
    blocks for the rows it touches. `refs` and `slots` only grow, and a ref keeps its slot; slots from `count` on are of a later one."""
    last: int
    mark: int
    dim: int
    refs: list[str]
    slots: dict[str, int]
    count: int
    blocks: tuple[tuple[np.ndarray, np.ndarray], ...]  # vectors and which of them are live

    def closest(self, q: np.ndarray, limit: int, only: Collection[str] | None) -> list[tuple[float, str]]:
        if only is None:
            scores = [np.where(live, _dot(m, q), -np.inf) for m, live in self.blocks]
            sims = np.concatenate(scores)[:self.count] if scores else np.zeros(0, dtype=np.float32)
            slots = None
        else:
            slots = np.fromiter((s for s in {self.slots.get(r, self.count) for r in only} if s < self.count), dtype=np.int64)
            sims = np.full(len(slots), -np.inf, dtype=np.float32)
            for b in np.unique(slots // BLOCK):
                at = np.flatnonzero(slots // BLOCK == b)
                m, live = self.blocks[b]
                rows = slots[at] % BLOCK
                sims[at] = np.where(live[rows], _dot(m[rows], q), -np.inf)
        limit = min(limit, int(np.isfinite(sims).sum()))
        if limit <= 0:
            return []
        edge = np.partition(sims, len(sims) - limit)[len(sims) - limit]
        top = np.flatnonzero(sims >= edge)  # with every row that ties with the last one, so that the order below decides
        return sorted(((float(sims[i]), self.refs[i if slots is None else slots[i]]) for i in top), key=lambda h: (-h[0], h[1]))[:limit]


class Vectors:
    """The embedding model and the stored vectors in memory. One instance serves many threads, each with a connection of its own."""

    def __init__(self, provider: str, model: str, cache_dir: str) -> None:
        self.provider, self.cache_dir = provider, cache_dir
        self.model = f"hashing-{HASH_DIM}" if provider == "hashing" else model
        self._encoder: Any = None
        self._encoder_lock = threading.Lock()
        self._queries: OrderedDict[str, np.ndarray] = OrderedDict()
        self._kinds: dict[str, _Loaded] = {}
        self._kinds_lock = threading.Lock()
        self._checked = threading.local()

    # --- texts to vectors ---

    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
        """L2-normalised float32 matrix, one row per text. `query=True` applies the model's query prefix."""
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        s = settings()
        prefix = s["query_prefix"] if query else s["doc_prefix"]
        texts = [(prefix + t)[: int(s["max_chars"]) + len(prefix)] for t in texts]
        if self.provider == "hashing":
            return _normalize(np.stack([_hash_vec(t) for t in texts]))
        with self._encoder_lock:
            if self._encoder is None:
                self._encoder = _load_encoder(self.model, self.cache_dir)
        return _normalize(np.stack([np.asarray(v, dtype=np.float32) for v in self._encoder.embed(texts, batch_size=int(s["batch_size"]))]))

    def _query(self, text: str) -> np.ndarray:
        """The vector of a query; the last ones are kept, because one search asks for several kinds."""
        with self._encoder_lock:
            known = self._queries.get(text)
        if known is None:
            known = self.embed([text], query=True)[0]
            with self._encoder_lock:
                self._queries[text] = known
                while len(self._queries) > 64:
                    self._queries.popitem(last=False)
        return known

    # --- stored vectors ---

    def search(self, conn: Connection, text: str, kinds: Sequence[str], limit: int, only: Collection[str] | None = None) -> list[dict[str, Any]]:
        """Cosine ranking of `text` (English) against the stored vectors, changed rows included: `{kind, ref, score}`, best first.
        `only`: nothing but these refs. Empty when nothing is embedded yet."""
        if "segment" in kinds and outside.is_locked(conn):  # first: before a vector is loaded or compared
            raise outside.error("how near a text is to a guess says what stands in it", "`fsh search` finds cards by their meaning")
        kinds = [k for k in dict.fromkeys(kinds) if has_vectors(conn, k, self)]
        if not kinds or limit <= 0 or (only is not None and not only):
            return []
        q = self._query(text)
        near = lambda k, n: self._current(conn, k, len(q)).closest(q, n, only)
        hits = [{"kind": k, "ref": ref, "score": score} for k in kinds for score, ref in (_seen_by_an_agent(conn, k, near, limit) if k in OPEN and outside.is_locked(conn) else near(k, limit))]
        return sorted(hits, key=lambda h: -h["score"])[:limit]

    def _current(self, conn: Connection, kind: str, dim: int) -> _Loaded:
        """The vectors as `conn` sees them now. When neither `db.moved` (another connection wrote) nor the newest mark (this one wrote,
        rolled back, or had a backup restored into it) has moved, nothing has to be looked up. `db.moved` counts per connection, so it
        is kept per thread; what has changed, the numbers in the database say, which are the same for all."""
        if not _has_counter(conn):
            return self._read_all(conn, kind, dim, 0, 0)  # nothing tells what has changed, so nothing is kept
        moved = (moved_by_others(conn), conn.execute("SELECT mark FROM vector_log ORDER BY seq DESC LIMIT 1").fetchone()[0])
        checked = self._checked.__dict__.setdefault("kinds", {})
        with self._kinds_lock:
            have = self._kinds.get(kind)
            last_moved, last_seen = checked.get(kind, (None, None))
            if have is not None and have.dim == dim and last_seen is have and last_moved == moved:
                return have
            with _one_view(conn):
                now = self._read(conn, kind, dim, have)
            self._kinds[kind] = now
        checked[kind] = (moved, now)
        return now

    def _read(self, conn: Connection, kind: str, dim: int, have: _Loaded | None) -> _Loaded:
        """`have` with the rows of a higher number, or everything when `have` is not an earlier state of this database."""
        last, mark = conn.execute("SELECT seq, mark FROM vector_log ORDER BY seq DESC LIMIT 1").fetchone()
        if have is not None:
            seen = conn.execute("SELECT mark FROM vector_log WHERE seq = ?", (have.last,)).fetchone()
            if have.dim != dim or seen is None or seen[0] != have.mark:
                have = None
            elif have.last == last:
                return have
        if have is None:
            return self._read_all(conn, kind, dim, last, mark)
        changes = _Changes(dim, have.refs, have.slots, list(have.blocks))
        changes.put([(r[0], b"") for r in conn.execute("SELECT ref FROM vector_log WHERE seq > ? AND kind = ? AND model = ?", (have.last, kind, self.model)) if r[0] in have.slots])
        return changes.loaded(conn.execute("SELECT ref, vector FROM embeddings WHERE model = ? AND kind = ? AND seq > ? ORDER BY seq", (self.model, kind, have.last)), last, mark)

    def _read_all(self, conn: Connection, kind: str, dim: int, last: int, mark: int) -> _Loaded:
        return _Changes(dim, [], {}, []).loaded(conn.execute(f"SELECT ref, vector FROM embeddings WHERE model = ? AND kind = ? ORDER BY {'seq' if _has_counter(conn) else 'ref'}", (self.model, kind)), last, mark)

    def sync(self, conn: Connection, kinds: Sequence[str], limit: int | None = None) -> dict[str, Any]:
        """Embed every row without an up-to-date vector, empty the vectors of rows that are no longer active, and count the common words
        again when that is due. Idempotent; each 256 rows are one transaction, so a sync that was stopped goes on where it was."""
        kinds = list(kinds)
        for kind in kinds:
            if kind not in KINDS:
                raise CliError("USAGE", f"unknown kind {kind!r}", f"one of {', '.join(KINDS)}")
        report = {}
        for kind in kinds:
            todo, gone = _plan(conn, kind, self.model)
            for i in range(0, len(gone), 256):
                with transaction(conn):
                    for ref in _inactive(conn, kind, gone[i:i + 256]):
                        drop_vector(conn, kind, ref)
            todo, done = todo[:limit], 0
            for i in range(0, len(todo), 256):
                done += self._embed_rows(conn, kind, todo[i:i + 256])
            report[kind] = {"embedded": done, "remaining": len(todo) - done}
        fts.count_common_words(conn)
        return {"model": self.model, "kinds": report}

    def _embed_rows(self, conn: Connection, kind: str, refs: list[str]) -> int:
        texts = list(_texts(conn, kind, refs))
        vectors = self.embed([t for _, t in texts])
        done = 0
        with transaction(conn):
            now = dict(_texts(conn, kind, refs))  # embedding takes seconds: what changed or went meanwhile is left for the next sync
            for (ref, text), v in zip(texts, vectors):
                if now.get(ref) != text:
                    continue
                conn.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES (?, ?, ?, ?, ?, ?) "
                             "ON CONFLICT(kind, ref, model) DO UPDATE SET dim = excluded.dim, text_hash = excluded.text_hash, vector = excluded.vector, "
                             "created_at = strftime('%Y-%m-%dT%H:%M:%SZ','now')", (kind, ref, self.model, int(v.shape[0]), _h(text), v.tobytes()))
                done += 1
        return done


class _Changes:
    """Puts rows into the blocks of a new `_Loaded`; a block that an older one still uses is copied first."""

    def __init__(self, dim: int, refs: list[str], slots: dict[str, int], blocks: list[tuple[np.ndarray, np.ndarray]]) -> None:
        self.dim, self.refs, self.slots, self.blocks = dim, refs, slots, blocks
        self.mine: set[int] = set()

    def loaded(self, rows: Cursor, last: int, mark: int) -> _Loaded:
        while part := rows.fetchmany(BLOCK):
            self.put(part)
        return _Loaded(last, mark, self.dim, self.refs, self.slots, len(self.refs), tuple(self.blocks))

    def put(self, rows: Sequence[Sequence[Any]]) -> None:
        """(ref, blob) rows; a blob that is empty or of another length makes the row dead."""
        if not rows:
            return
        at = np.empty(len(rows), dtype=np.int64)
        for i, (ref, _) in enumerate(rows):
            slot = self.slots.get(ref)
            if slot is None:
                slot = self.slots[ref] = len(self.refs)
                self.refs.append(ref)
            at[i] = slot
        good = np.fromiter((len(blob) == 4 * self.dim for _, blob in rows), dtype=bool, count=len(rows))
        vectors = np.zeros((len(rows), self.dim), dtype=np.float32)
        vectors[good] = np.frombuffer(b"".join(blob for _, blob in rows if len(blob) == 4 * self.dim), dtype=np.float32).reshape(-1, self.dim)
        for b in np.unique(at // BLOCK).tolist():
            while b >= len(self.blocks):
                self.mine.add(len(self.blocks))
                self.blocks.append((np.zeros((BLOCK, self.dim), dtype=np.float32), np.zeros(BLOCK, dtype=bool)))
            if b not in self.mine:
                self.mine.add(b)
                self.blocks[b] = (self.blocks[b][0].copy(), self.blocks[b][1].copy())
            here = at // BLOCK == b
            self.blocks[b][0][at[here] % BLOCK] = vectors[here]
            self.blocks[b][1][at[here] % BLOCK] = good[here]


# --- the same for callers that hold no `Vectors` -------------------------------------------------------------------------

_shared: dict[tuple[str, str, str], Vectors] = {}
_shared_lock = threading.Lock()


def shared() -> Vectors:
    """The `Vectors` of this process for the configured model, one for all threads."""
    s = settings()
    with _shared_lock:
        return _shared.setdefault((s["provider"], s["model"], s["cache_dir"]), Vectors(s["provider"], s["model"], s["cache_dir"]))


def model_id(vectors: Vectors | None = None) -> str:
    return (vectors or shared()).model


def embed_texts(texts: list[str], *, query: bool = False) -> np.ndarray:
    return shared().embed(texts, query=query)


def embed_query(text: str) -> np.ndarray:
    return embed_texts([text], query=True)[0]


def sync(conn: Connection, kinds: Iterable[str] = ("card", "person", "skill"), limit: int | None = None, vectors: Vectors | None = None) -> dict[str, Any]:
    """Embed every row without an up-to-date vector for the current model. Idempotent and resumable."""
    return (vectors or shared()).sync(conn, list(kinds), limit)


def status(conn: Connection, vectors: Vectors | None = None) -> dict[str, Any]:
    v = vectors or shared()
    out: dict[str, Any] = {"model": v.model, "provider": v.provider, "kinds": {}}
    for kind in KINDS:
        n = conn.execute(f"SELECT COUNT(*) FROM embeddings WHERE kind = ? AND model = ? AND {LIVE}", (kind, v.model)).fetchone()[0]
        out["kinds"][kind] = {"embedded": n, "pending": len(_plan(conn, kind, v.model)[0])}
    out["other_models"] = [dict(r) for r in conn.execute(f"SELECT model, kind, COUNT(*) AS n FROM embeddings WHERE model != ? AND {LIVE} GROUP BY model, kind", (v.model,))]
    return out


def vector_search(conn: Connection, query: str, kinds: Iterable[str] = ("card",), limit: int = 50, vectors: Vectors | None = None) -> list[dict[str, Any]]:
    """Cosine ranking of `query` (English) against stored vectors of the current model. Empty when nothing is embedded yet."""
    return (vectors or shared()).search(conn, query, list(kinds), limit)


def has_vectors(conn: Connection, kind: str = "card", vectors: Vectors | None = None) -> bool:
    return conn.execute(f"SELECT 1 FROM embeddings WHERE kind = ? AND model = ? AND {LIVE} LIMIT 1", (kind, model_id(vectors))).fetchone() is not None
