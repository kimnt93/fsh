"""Documents: PDF, EPUB, DOCX, HTML, TXT/MD and audio/video recordings (specs/05 §2.11). Nothing is ignored: scanned
pages are OCRed when `ocrmypdf` is installed, recordings go through Whisper."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote, urlsplit

from fsh.core import config, evidence, http, transcribe
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record
from fsh.core.segments import clean_text, html_to_markdown, paragraph_segments, refs, transcript_windows

TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".csv"}
HTML_EXT = {".html", ".htm", ".xhtml"}
BOOK_PAGES = 80
LARGEST = 100 * 1024 * 1024  # of a document that is loaded
MIN_PAGE_CHARS = 50
# What one file may take. `child` gets these from the process that starts it.
MEMORY = 3 * 1024 ** 3  # bytes, also of what is only reserved
SECONDS = 300
PAGES = 10_000
TEXT = 50_000_000  # characters of a PDF
UNPACKED = 500 * 1024 ** 2  # bytes of a zip, all parts together
PART = 100 * 1024 ** 2  # of one part
PARTS = 20_000
LIMITS = ("MEMORY", "SECONDS", "PAGES", "TEXT", "UNPACKED", "PART", "PARTS")


def sha256_file(p: Path) -> str:
    return transcribe.sha_file(p)


def doc_id(path: Path, source_id: str | None) -> str:
    if source_id:
        return source_id
    return f"file:{sha256_file(path)[:16]}"


# --- a file that nobody trusts --------------------------------------------------------------------------------------------------------
# A PDF, an e-book, a Word document and a web page are read in a process of their own, which gets so much memory and so many seconds and ends with them.

def _apart(path: Path, kind: str) -> dict[str, Any]:
    """What `_READ[kind]` makes of this file, or one clear error."""
    limits = {n: globals()[n] for n in LIMITS}
    try:
        p = subprocess.run([sys.executable, "-I", "-c", "from fsh.adapters.document import child; child()", json.dumps([str(path.absolute()), kind, limits])], stdin=subprocess.DEVNULL, capture_output=True, timeout=SECONDS + 30)
        said = json.loads(p.stdout)
    except subprocess.TimeoutExpired:
        said = {}
    except ValueError:  # it was ended before it could say anything
        said = {}
    if "read" in said:
        return said["read"]
    code, message, hint = said.get("error") or ("LIMIT_REACHED", f"{path.name} takes more memory or time to read than fsh gives a file ({MEMORY // 1024 ** 2} MB, {SECONDS} seconds)", "leave this file out, or read a smaller part of it")
    raise CliError(code, message, hint)


def child() -> None:
    """The other side of `_apart`."""
    import logging
    path, kind, limits = json.loads(sys.argv[1])
    globals().update(limits)
    try:
        import resource
        for what, most in ((resource.RLIMIT_AS, MEMORY), (resource.RLIMIT_CPU, SECONDS), (resource.RLIMIT_CORE, 0)):
            resource.setrlimit(what, (most, most))
    except (ImportError, ValueError, OSError):  # not on every system: the seconds of `_apart` hold everywhere
        pass
    logging.disable(logging.CRITICAL)
    try:
        said = {"read": _READ[kind](Path(path))}
    except CliError as e:
        said = {"error": [e.code, e.message, e.hint]}
    except Exception as e:  # a broken file breaks a reader in many ways
        if _no_memory(e):
            return
        said = {"error": ["VALIDATION_ERROR", f"{Path(path).name} is no {kind} that fsh can read ({type(e).__name__})", "the file is broken or something else than its name says"]}
    sys.stdout.write(json.dumps(said))


def _no_memory(e: BaseException | None) -> bool:
    """Python says it in several ways, by where the memory ran out: also in a system call, in an import, and inside itself (`SystemError`). A library may
    have made an error of its own of it."""
    while e:
        if isinstance(e, (MemoryError, SystemError)) or getattr(e, "errno", None) == errno.ENOMEM or isinstance(e, ImportError) and any(m in str(e) for m in (os.strerror(errno.ENOMEM), "failed to map segment from shared object")):
            return True
        e = e.__cause__ or e.__context__
    return False


def _too_much(what: str) -> CliError:
    return CliError("LIMIT_REACHED", f"the file has more {what} than fsh reads", "leave this file out, or read a smaller part of it")


# --- PDF ------------------------------------------------------------------------------------------------------------------------------

def _pdf(path: Path) -> dict[str, Any]:
    """The text of each page, in the order of the pages. A page that cannot be read is empty and is counted."""
    from pypdf import PdfReader
    reader = PdfReader(path)
    if reader.is_encrypted and not reader.decrypt(""):
        raise CliError("UNSUPPORTED", f"{path.name} is locked with a password", "save a copy without the password, and read that")
    pages: list[str] = []
    broken = size = 0
    if len(reader.pages) > PAGES:
        raise _too_much("pages")
    for i in range(len(reader.pages)):
        try:
            pages.append(_written(reader.pages[i].extract_text()))
        except Exception as e:
            if _no_memory(e):
                raise
            pages.append("")
            broken += 1
        size += len(pages[-1])
        if size > TEXT:
            raise _too_much("text")
    if not pages or broken == len(pages):
        raise CliError("VALIDATION_ERROR", f"no page of {path.name} can be read", "the file is broken")
    about = {NAMES.get(k, k[1:].lower()): _written(str(v)) for k, v in (reader.metadata or {}).items() if k in NAMES and v}
    return {"pages": pages, "meta": {"format": _written(reader.pdf_header).removeprefix("%").replace("-", " "), **about, **({"unreadable_pages": broken} if broken else {})}}


NAMES = {"/Title": "title", "/Author": "author", "/Subject": "subject", "/Keywords": "keywords", "/Creator": "creator", "/Producer": "producer", "/CreationDate": "creationDate", "/ModDate": "modDate"}


def _written(text: str) -> str:
    """Half of a character pair, which a broken font may give, cannot be stored."""
    return text.encode("utf-8", "replace").decode("utf-8").replace("\x00", "")


def pdf_segments(path: Path, ocr: str = "auto") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    read = _apart(path, "pdf")
    pages, meta = read["pages"], read["meta"]
    n_pages = len(pages)
    low = [i for i, t in enumerate(pages) if len(t.strip()) < MIN_PAGE_CHARS]
    ocred = 0
    if ocr != "off" and low and (ocr == "force" or shutil.which("ocrmypdf")):
        try:
            with tempfile.TemporaryDirectory() as there:
                out = Path(there) / "ocr.pdf"
                subprocess.run(["ocrmypdf", "--force-ocr" if ocr == "force" else "--skip-text", "--quiet", str(path.absolute()), str(out)], check=True, capture_output=True, timeout=1800)
                again = _apart(out, "pdf")["pages"]
            if len(again) == n_pages:
                ocred = sum(1 for i in low if len(again[i].strip()) >= MIN_PAGE_CHARS)
                pages = again
        except (subprocess.SubprocessError, OSError, CliError):
            pass
    segs = [{"seq": 0, "kind": "page", "locator": {"page": i + 1}, "text": t.strip()} for i, t in enumerate(pages) if t.strip()]
    meta.update({"pages": n_pages, "ocr_pages": ocred, "empty_pages": n_pages - len(segs)})
    return segs, meta


# --- files that are a zip -------------------------------------------------------------------------------------------------------------

class _Parts:
    """The parts of a zip in memory: nothing is written to the disk, and what is unpacked is counted while it is, whatever the zip says of its sizes."""

    def __init__(self, path: Path) -> None:
        self.zip = zipfile.ZipFile(path)
        self.names = {i.filename for i in self.zip.infolist()}
        self.left = UNPACKED
        if len(self.zip.infolist()) > PARTS:
            raise _too_much("parts")

    def __getitem__(self, name: str) -> bytes:
        return b"".join(self._pieces(name))

    def _pieces(self, name: str) -> Iterator[bytes]:
        size = 0
        with self.zip.open(name) as f:
            while piece := f.read(1024 * 1024):
                size, self.left = size + len(piece), self.left - len(piece)
                if size > PART or self.left < 0:
                    raise _too_much("data inside when it is unpacked")
                yield piece

    def count(self) -> None:
        """Unpack everything once and keep nothing, for a library that does not count."""
        for name in self.names:
            for _ in self._pieces(name):
                pass


def _xml(data: bytes) -> Any:
    """No entity is replaced and nothing is loaded, so a file can neither blow itself up nor bring another one in."""
    from lxml import etree
    return etree.fromstring(data, etree.XMLParser(recover=True, resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False))


def _tag(element: Any) -> str:
    return element.tag.rpartition("}")[2] if isinstance(element.tag, str) else ""


def _within(folder: str, href: str, name: str) -> str:
    """The part that this address means. One that leads out of the zip means nothing there."""
    at = posixpath.normpath(posixpath.join(folder, unquote(href.partition("#")[0])))
    if at.startswith(("..", "/")) or "\\" in at:
        raise CliError("VALIDATION_ERROR", f"{name} names a part outside of itself", "the file is broken or wants to read another file: leave it out")
    return at


OLD_FIRST_LINE = "<?xml version='1.0' encoding='utf-8'?>\n"


def _epub(path: Path) -> dict[str, Any]:
    """The documents of the book in the order of its spine, then those that the spine leaves out. A paragraph is counted as fsh has always counted it: until
    FSH-10 the first line of each document was that of the XML, and it still takes its place, so that a quote is found where it was stored."""
    from lxml import etree, html
    parts = _Parts(path)
    if "META-INF/container.xml" not in parts.names:
        raise CliError("VALIDATION_ERROR", f"{path.name} is no EPUB: it does not say where its book is", "the file is broken or something else than its name says")
    roots = [e.get("full-path") for e in _xml(parts["META-INF/container.xml"]).iter() if _tag(e) == "rootfile" and e.get("media-type") == "application/oebps-package+xml"]
    if not roots or _within("", roots[-1] or "", path.name) not in parts.names:
        raise CliError("VALIDATION_ERROR", f"{path.name} is no EPUB: its book is not in it", "the file is broken")
    opf = _within("", roots[-1], path.name)
    package = _xml(parts[opf])
    items = {e.get("id"): e for e in package.iter() if _tag(e) == "item" and e.get("href")}
    order = [items[e.get("idref")] for e in package.iter() if _tag(e) == "itemref" and e.get("idref") in items]
    documents = [e for e in order if e.get("media-type") in ("application/xhtml+xml", "text/html")] + [e for e in items.values() if e.get("media-type") == "application/xhtml+xml"]
    locked = {posixpath.normpath(unquote(e.get("URI") or "")) for e in _xml(parts["META-INF/encryption.xml"]).iter() if _tag(e) == "CipherReference"} if "META-INF/encryption.xml" in parts.names else set()
    segs: list[dict[str, Any]] = []
    done: set[str] = set()
    missing = 0
    for e in documents:
        part = _within(posixpath.dirname(opf), e.get("href"), path.name)
        if part in done:
            continue
        done.add(part)
        if part not in parts.names:
            missing += 1
            continue
        if part in locked:
            raise CliError("UNSUPPORTED", f"{path.name} is locked by its shop", "only the reader of that shop opens it; read a book without such a lock")
        text = _decoded(parts[part])
        if not text.strip():
            continue
        page = html.document_fromstring(text.encode("utf-8"), parser=html.HTMLParser(encoding="utf-8"))
        whole = etree.fromstring(b'<html xmlns="http://www.w3.org/1999/xhtml"></html>')
        there, body = etree.SubElement(whole, "body"), page.find("body")
        lead = clean_text((body.text if body is not None else "") or "")
        there.extend([] if body is None else list(body))
        md = html_to_markdown(OLD_FIRST_LINE + etree.tostring(whole, pretty_print=True, encoding="unicode"))
        title = (re.search(r"^#+\s*(.+)$", md, re.M) or [None, unquote(e.get("href"))])[1].strip()
        for pi, p in enumerate(paragraph_segments(md, min_len=40)):
            words = p["text"].removeprefix(clean_text(html_to_markdown(OLD_FIRST_LINE))).strip() if pi == 0 else p["text"]
            if words := "\n\n".join(filter(None, (lead if pi == 0 else "", words))):  # text of the body beside its elements was lost before
                segs.append({"seq": 0, "kind": "paragraph", "locator": {"chapter": title, "para": pi}, "text": words})
    said = {k: next(("".join(e.itertext()).strip() for e in package.iter() if _tag(e) == tag), None) for k, tag in (("title", "title"), ("author", "creator"))}
    return {"segments": segs, "meta": {k: v for k, v in {**said, "chapters": len(done) if segs else 0, "missing_chapters": missing}.items() if v}}


def _decoded(data: bytes) -> str:
    """As the file says itself: by its first bytes, or in the first line of the XML; else UTF-8, as the format wants it."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    said = re.match(rb"\s*<\?xml[^>]{0,200}?encoding\s*=\s*[\"']([A-Za-z0-9._-]{1,40})", data.removeprefix(b"\xef\xbb\xbf"))
    try:
        return data.decode(said[1].decode() if said else "utf-8", "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def epub_segments(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    read = _apart(path, "epub")
    return read["segments"], read["meta"]


def _docx(path: Path) -> dict[str, Any]:
    _Parts(path).count()
    import docx
    d = docx.Document(str(path))
    text = "\n\n".join(p.text for p in d.paragraphs if p.text.strip())
    for t in d.tables:
        text += "\n\n" + "\n".join(" | ".join(c.text.strip() for c in row.cells) for row in t.rows)
    props = d.core_properties
    return {"segments": paragraph_segments(text, min_len=40), "meta": {k: v for k, v in {"title": props.title, "author": props.author}.items() if v}}


def docx_segments(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    read = _apart(path, "docx")
    return read["segments"], read["meta"]


def _html(path: Path) -> dict[str, Any]:
    return {"segments": paragraph_segments(html_to_markdown(path.read_text("utf-8", "replace")), min_len=40), "meta": {}}


_READ = {"pdf": _pdf, "epub": _epub, "docx": _docx, "html": _html}


def recording_segments(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    res = transcribe.transcribe(str(path))
    return transcript_windows(transcribe.as_entries(res)), {"language": res.get("language"), "duration_sec": res.get("duration_sec")}


def read_file(path: Path, ocr: str = "auto") -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """Return (segments, metadata, kind) for a file chosen by its content/extension."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        s, m = pdf_segments(path, ocr)
        return s, m, "pdf"
    if ext == ".epub":
        s, m = epub_segments(path)
        return s, m, "epub"
    if ext == ".docx":
        s, m = docx_segments(path)
        return s, m, "docx"
    if ext in HTML_EXT:
        return _apart(path, "html")["segments"], {}, "html"
    if ext in TEXT_EXT or not ext:
        return paragraph_segments(path.read_text("utf-8", "replace"), min_len=40), {}, "text"
    if ext in transcribe.AUDIO_EXT | transcribe.VIDEO_EXT:
        s, m = recording_segments(path)
        return s, m, "recording"
    raise CliError("UNSUPPORTED", f"cannot read {ext or 'files without extension'}", "supported: pdf epub docx html txt md and audio/video")


def build_record(path: Path, source_id: str | None = None, title: str | None = None, author: str | None = None, ocr: str = "auto", url: str | None = None) -> dict[str, Any]:
    segs, meta, kind = read_file(path, ocr)
    if not segs:
        segs = [{"seq": 0, "kind": "page", "locator": {"page": 1}, "text": f"(no extractable text in {path.name})"}]
    pages = meta.get("pages") or 0
    ctype = "recording" if kind == "recording" else "book" if (kind == "epub" or pages > BOOK_PAGES) else "paper" if kind == "pdf" and (source_id or "").startswith("arxiv:") else "file"
    cid = doc_id(path, source_id)
    platform = cid.split(":", 1)[0] if cid.split(":", 1)[0] in ("book", "arxiv", "file") else "file"
    r = refs("\n".join(s["text"] for s in segs[:200]))
    return content_record(cid, platform, ctype if ctype != "recording" else "file", segs, url=url, title=title or meta.get("title") or path.stem, author={"handle": author or meta.get("author")},
                          language=meta.get("language"), links=r["links"][:200], mentions=[], fetch_method=f"document:{kind}", extra={**meta, "file": path.name, "kind": kind, "sha256": sha256_file(path), "recording": kind == "recording", **evidence.authors([author or meta.get("author")])},
                          source={"id": f"file:site:local", "kind": "site", "title": "Local files"} if cid.startswith("file:") else None)


def download(url: str) -> Path:
    d = config.data_dir() / "papers"
    d.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=d, prefix="load-", delete=False) as f:
        part = Path(f.name)
        try:
            r = http.get(None, url, limit=LARGEST, seconds=600, into=f)
            f.close()
            ext = Path(urlsplit(url).path).suffix or (".pdf" if "pdf" in r.headers.get("content-type", "") else ".html")
            return part.replace(d / (hashlib.sha1(url.encode()).hexdigest()[:16] + ext))
        finally:
            part.unlink(missing_ok=True)


class Document(PlatformAdapter):
    platform = "file"
    capabilities = frozenset({"fetch", "scan"})
    opts = {"fetch": [(("--title",), {}), (("--author",), {}), (("--source-id",), {}), (("--ocr",), {"default": "auto", "choices": ["auto", "force", "off"]})]}

    def fetch(self, item, *, title=None, author=None, source_id=None, ocr="auto", **_):
        url = item if item.startswith("http") else None
        path = download(item) if url else Path(item).expanduser()
        if not path.exists():
            raise CliError("NOT_FOUND", f"{item} does not exist")
        return build_record(path, source_id, title, author, ocr, url)

    def scan_dir(self, directory: str | None = None) -> list[tuple[Path, dict[str, Any] | None, str | None]]:
        d = Path(directory) if directory else config.data_dir() / "inbox" / "documents"
        d.mkdir(parents=True, exist_ok=True)
        out: list[tuple[Path, dict[str, Any] | None, str | None]] = []
        for p in sorted(x for x in d.iterdir() if x.is_file()):
            try:
                out.append((p, build_record(p), None))
            except CliError as e:
                out.append((p, None, e.message))
        return out

    def _scan(self, args, conn):
        from fsh.core import content, runs, shown
        from fsh.core.platform import write_record
        results = []
        for path, rec, err in self.scan_dir(args.dir):
            if rec is None:
                results.append({"file": path.name, "status": "skipped", "reason": err})
                continue
            entry = {"file": path.name, "id": rec["id"], "segments": len(rec["segments"]), "record_path": write_record(rec)}
            if args.ingest:
                entry["ingest"] = content.add_content(conn, rec, runs.resolve_run(conn, args.run))
                entry["id"] = shown.stored(conn, rec["id"])
                done = path.parent / "done"
                done.mkdir(exist_ok=True)
                path.rename(done / path.name)
            results.append(entry)
        return {"files": results, "moved_to_done": bool(args.ingest)}

    verbs = {"scan": ([(("--dir",), {"help": "folder to scan (default: data/inbox/documents)"}), (("--ingest",), {"action": "store_true"})], _scan)}
