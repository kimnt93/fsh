"""Documents that somebody else has made: a good one gives the pages, chapters and paragraphs that it gave before FSH-10, and a broken, an oversized or a
malicious one gives one clear error, in bounded time and memory."""

from __future__ import annotations

import io
import json
import logging
import time
from pathlib import Path

import pytest

from fsh.adapters import document
from fsh.core.output import CliError
from tests.integration import documents
from tests.integration.documents import CONTAINER, epub, packed, pdf, said

RECORDED = Path(__file__).resolve().parents[1] / "fixtures/documents"
OLD_BOOKS, OLD_PAPERS = (json.loads((RECORDED / f"{n}.json").read_text(encoding="utf-8")) for n in ("epub", "pdf"))
FIRST_LINE = "xml version='1.0' encoding='utf-8'?"  # the old reader took the first line of the XML for text
CHAPTER = [("one.xhtml", f"<h1>One</h1><p>{said('First')}</p>")]


def read(tmp_path: Path, body: bytes, ext: str = ".epub"):
    f = tmp_path / f"file{ext}"
    f.write_bytes(body)
    return document.read_file(f, ocr="off")


def refused(tmp_path: Path, body: bytes, ext: str = ".epub") -> CliError:
    since = time.monotonic()
    with pytest.raises(CliError) as e:
        read(tmp_path, body, ext)
    assert time.monotonic() - since < 120 and e.value.message and e.value.hint, "one clear error, and no long wait"
    assert "Traceback" not in e.value.message and "\n" not in e.value.message
    return e.value


# --- the same places as before ---------------------------------------------------------------------------------------------------------------

def places(name: str) -> list[dict]:
    kept = [{**s, "text": s["text"].removeprefix(FIRST_LINE).strip()} for s in OLD_BOOKS[name]["segments"]]
    return [s for s in kept if s["text"]]


@pytest.mark.parametrize("name", [n for n in documents.BOOKS if n != "text beside the paragraphs"])
def test_a_book_gives_the_chapters_and_paragraphs_that_it_gave_before(tmp_path, name):
    segments, meta, kind = read(tmp_path, documents.BOOKS[name])
    assert kind == "epub" and segments == places(name) and meta == OLD_BOOKS[name]["meta"]


def test_text_beside_the_paragraphs_is_kept_now_and_moves_no_paragraph(tmp_path):
    segments, _, _ = read(tmp_path, documents.BOOKS["text beside the paragraphs"])
    old = places("text beside the paragraphs")
    assert [s["locator"] for s in segments] == [s["locator"] for s in old] and segments[1:] == old[1:]
    assert segments[0]["text"] == f"{said('Text without an element')}\n\n{old[0]['text']}"


def test_the_spine_orders_the_chapters_and_each_paragraph_keeps_its_place(tmp_path):
    segments, _, _ = read(tmp_path, documents.OTHER_ORDER)
    assert [s["locator"]["chapter"] for s in segments] == ["One", "One", "Two", "Two"]
    assert sorted(map(json.dumps, segments)) == sorted(map(json.dumps, places("the spine has another order")))


@pytest.mark.parametrize("name", documents.PAPERS)
def test_a_pdf_gives_the_text_on_the_pages_where_it_was_before(tmp_path, name):
    segments, meta, _ = read(tmp_path, documents.PAPERS[name], ".pdf")
    old = OLD_PAPERS[name]
    assert [{"locator": s["locator"], "text": s["text"]} for s in segments] == old["segments"]
    assert meta == {**old["meta"], "pages": old["pages"], "ocr_pages": 0, "empty_pages": old["pages"] - len(old["segments"])}


# --- what is read of a book ------------------------------------------------------------------------------------------------------------------

def test_a_book_in_another_encoding_is_read_as_it_says(tmp_path):
    page = lambda name: f'<?xml version="1.0" encoding="{name}"?><html xmlns="http://www.w3.org/1999/xhtml"><head/><body><h1>Größe</h1><p>{said("Überhang")}</p></body></html>'
    parts = {"META-INF/container.xml": CONTAINER.format("c.opf"), "c.opf": epub_package(["a.xhtml", "b.xhtml", "c.xhtml"]),
             "a.xhtml": page("iso-8859-1").encode("latin-1"), "b.xhtml": page("utf-16").encode("utf-16"), "c.xhtml": page("no-such-code").encode()}
    segments, _, _ = read(tmp_path, packed(parts))
    assert [s["locator"]["chapter"] for s in segments] == ["Größe"] * 6 and sum(s["text"].startswith("Überhang") for s in segments) == 3


def epub_package(names: list[str], extra: str = "", title: str = "T") -> str:
    items = "".join(f'<item id="i{n}" href="{name}" media-type="application/xhtml+xml"/>' for n, name in enumerate(names))
    return (f'<?xml version="1.0"?>{extra}<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title></metadata>'
            f'<manifest>{items}</manifest><spine>{"".join(f"""<itemref idref="i{n}"/>""" for n in range(len(names)))}</spine></package>')


def test_a_chapter_that_is_not_there_is_counted_and_the_others_are_read(tmp_path):
    parts = {"META-INF/container.xml": CONTAINER.format("c.opf"), "c.opf": epub_package(["gone.xhtml", "one.xhtml"]), "one.xhtml": f"<p>{said('Here')}</p>"}
    segments, meta, _ = read(tmp_path, packed(parts))
    assert len(segments) == 1 and meta["missing_chapters"] == 1


# --- a broken and a malicious book -----------------------------------------------------------------------------------------------------------

def test_a_file_that_is_no_book(tmp_path):
    whole = epub(CHAPTER)
    for body in (b"", b"no zip at all", whole[:200], whole[: len(whole) // 2], packed({"a.txt": "x"}), packed({"META-INF/container.xml": CONTAINER.format("nowhere.opf")}),
                 packed({"META-INF/container.xml": "<<<<"}), packed({"META-INF/container.xml": CONTAINER.format("c.opf"), "c.opf": "not xml"})):
        assert refused(tmp_path, body).code == "VALIDATION_ERROR"


def test_a_part_with_wrong_data_is_an_error(tmp_path):
    body = bytearray(epub([("one.xhtml", f"<p>{said('First', 30)}</p>")]))
    at = body.index(b"OEBPS/one.xhtml") + len(b"OEBPS/one.xhtml") + 20
    body[at:at + 20] = bytes(20)
    assert refused(tmp_path, bytes(body)).code == "VALIDATION_ERROR"


@pytest.mark.parametrize("way", ["../../../../etc/passwd", "%2e%2e/%2e%2e/etc/passwd", "/etc/passwd", "..\\\\..\\\\secret.txt", "file:///etc/passwd"])
def test_a_book_reads_nothing_outside_of_itself(tmp_path, way):
    (tmp_path / "secret.txt").write_text("a secret of this computer, long enough to be a paragraph of its own here")
    parts = {"META-INF/container.xml": CONTAINER.format("c.opf"), "c.opf": epub_package([way, "one.xhtml"]), "one.xhtml": f"<p>{said('Here')}</p>", "../secret.txt": f"<p>{said('An odd name')}</p>"}
    try:
        segments, _, _ = read(tmp_path, packed(parts))
    except CliError as e:
        assert e.code == "VALIDATION_ERROR" and "outside" in e.message
    else:
        assert [s["text"] for s in segments] == [said("Here")], "an address that means nothing in the book is a missing chapter"
    assert sorted(f.name for f in tmp_path.iterdir()) == ["file.epub", "secret.txt"], "and nothing is written"


def test_an_entity_brings_in_no_file_and_does_not_grow(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("a secret of this computer")
    outside = f'<!DOCTYPE package [<!ENTITY x SYSTEM "file://{secret}"><!ENTITY % p SYSTEM "file://{secret}">%p;]>'
    laughs = "<!DOCTYPE package [<!ENTITY a0 'ha'>" + "".join(f"<!ENTITY a{i} '{f'&a{i - 1};' * 10}'>" for i in range(1, 12)) + "]>"
    for extra, name in ((outside, "&x;"), (laughs, "&a11;")):
        parts = {"META-INF/container.xml": CONTAINER.format("c.opf"), "c.opf": epub_package(["one.xhtml"], extra, f"Title {name}"),
                 "one.xhtml": f'<?xml version="1.0"?>{extra.replace("package", "html", 1)}<html><body><p>{name} {said("Here")}</p></body></html>'}
        since = time.monotonic()
        segments, meta, _ = read(tmp_path, packed(parts))
        assert "secret" not in json.dumps([segments, meta]) and len(json.dumps([segments, meta])) < 2000 and time.monotonic() - since < 60


def test_a_book_that_unpacks_to_more_than_fsh_reads(tmp_path, monkeypatch):
    zeros = b" " * 3_000_000
    small = epub(CHAPTER, more={"OEBPS/huge.bin": zeros})
    monkeypatch.setattr(document, "PART", 1_000_000)
    assert read(tmp_path, small)[0], "a part that nobody reads is not unpacked"
    big = epub([("one.xhtml", " " * 3_000_000 + f"<p>{said('Here')}</p>")])
    assert len(big) < 10_000 and refused(tmp_path, big).code == "LIMIT_REACHED"
    monkeypatch.setattr(document, "PART", 100_000_000)
    monkeypatch.setattr(document, "UNPACKED", 5_000_000)
    assert refused(tmp_path, epub([(f"{i}.xhtml", " " * 3_000_000) for i in range(3)])).code == "LIMIT_REACHED", "all parts together"
    monkeypatch.setattr(document, "PARTS", 3)
    assert refused(tmp_path, small).code == "LIMIT_REACHED"


def test_the_sizes_that_a_zip_states_do_not_count(tmp_path, monkeypatch):
    """The header says 10 bytes."""
    import struct
    name, size = b"OEBPS/one.xhtml", 3_000_000
    body = bytearray(epub([("one.xhtml", '<?xml version="1.0"?>' + " " * (size - 21))]))
    entry = body.rindex(b"PK\x01\x02", 0, body.rindex(name))
    assert struct.unpack_from("<I", body, entry + 24)[0] == size
    struct.pack_into("<I", body, entry + 24, 10)
    monkeypatch.setattr(document, "PART", 1_000_000)
    assert refused(tmp_path, bytes(body)).code in ("LIMIT_REACHED", "VALIDATION_ERROR")


def test_a_book_with_the_lock_of_a_shop_says_so(tmp_path):
    lock = lambda part: f'<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData xmlns="http://www.w3.org/2001/04/xmlenc#"><CipherData><CipherReference URI="{part}"/></CipherData></EncryptedData></encryption>'
    got = refused(tmp_path, epub(CHAPTER, more={"META-INF/encryption.xml": lock("OEBPS/one.xhtml")}))
    assert got.code == "UNSUPPORTED" and "locked" in got.message
    assert read(tmp_path, epub(CHAPTER, more={"META-INF/encryption.xml": lock("OEBPS/font.otf")}))[0], "a locked font hides no text"


# --- a broken and a malicious PDF ------------------------------------------------------------------------------------------------------------

LINE = ["Some text of a page that is not trusted at all."]


def test_a_file_that_is_no_pdf(tmp_path):
    for body in (b"", b"hello", pdf(LINE)[:300], pdf(LINE * 3, end=False), pdf([]), b"%PDF-1.7\n" + bytes(5000)):
        assert refused(tmp_path, body, ".pdf").code == "VALIDATION_ERROR"


@pytest.mark.parametrize("kids, count", [("2 0 R", 1), ("6 0 R 2 0 R", 3)])
def test_a_page_tree_that_leads_back_to_itself(tmp_path, kids, count):
    assert refused(tmp_path, pdf(LINE, kids=kids, count=count), ".pdf").code == "VALIDATION_ERROR"


@pytest.mark.parametrize("count", [10 ** 9, 0, -5])
def test_the_number_of_pages_that_a_pdf_states_does_not_count(tmp_path, count):
    segments, meta, _ = read(tmp_path, pdf(LINE, count=count), ".pdf")
    assert [s["text"] for s in segments] == LINE and meta["pages"] == 1


def test_a_pdf_with_too_many_pages_or_too_much_text(tmp_path, monkeypatch):
    monkeypatch.setattr(document, "PAGES", 20)
    assert refused(tmp_path, pdf(LINE * 21), ".pdf").code == "LIMIT_REACHED" and len(read(tmp_path, pdf(LINE * 20), ".pdf")[0]) == 20
    assert refused(tmp_path, pdf(LINE, kids="6 0 R " * 5000, count=5000), ".pdf").code == "LIMIT_REACHED", "one page, five thousand times"
    monkeypatch.setattr(document, "TEXT", 200)
    assert refused(tmp_path, pdf(LINE * 10), ".pdf").code == "LIMIT_REACHED"


def test_a_pdf_that_unpacks_to_gigabytes(tmp_path):
    bomb = documents.bomb(2 ** 30)
    assert len(bomb) < 10_000
    assert refused(tmp_path, pdf(LINE * 2, content=bomb), ".pdf").code == "VALIDATION_ERROR"


# What a file gets, and one that takes far more: 25,000 pages of their own, and one page of a hundred lines that stands there 25,000 times, which is minutes of work.
TOO_MUCH = {"MEMORY": (60 * 1024 ** 2, lambda: pdf(LINE * 25_000)), "SECONDS": (1, lambda: pdf(["\n".join(LINE * 100)], kids="6 0 R " * 25_000, count=25_000))}


@pytest.mark.parametrize("limit", TOO_MUCH)
def test_a_file_that_takes_more_than_it_gets_ends_with_its_own_process(tmp_path, monkeypatch, limit):
    value, file = TOO_MUCH[limit]
    monkeypatch.setattr(document, limit, value)
    monkeypatch.setattr(document, "PAGES", 10 ** 6)  # neither the pages nor the text end it
    monkeypatch.setattr(document, "TEXT", 10 ** 12)
    e = refused(tmp_path, file(), ".pdf")
    assert e.code == "LIMIT_REACHED" and "more memory or time" in e.message


@pytest.mark.parametrize("megabytes", range(30, 121, 10))
def test_a_file_is_never_called_broken_when_only_the_memory_ran_out(tmp_path, monkeypatch, megabytes):
    """Wherever it runs out: while a library is loaded, in a system call or in the middle of a page."""
    monkeypatch.setattr(document, "MEMORY", megabytes * 1024 ** 2)
    try:
        assert len(read(tmp_path, pdf(LINE * 1000), ".pdf")[0]) == 1000
    except CliError as e:
        assert e.code == "LIMIT_REACHED", e.message


LIBRARY = "/usr/lib/python3.12/lib-dynload/_contextvars.cpython-312-x86_64-linux-gnu.so"


@pytest.mark.parametrize("message,code", [
    (f"{LIBRARY}: failed to map segment from shared object", "LIMIT_REACHED"),  # as CI has said it, without a reason
    (f"{LIBRARY}: cannot map zero-fill pages: Cannot allocate memory", "LIMIT_REACHED"),
    (f"{LIBRARY}: cannot open shared object file: No such file or directory", "VALIDATION_ERROR"),
    ("No module named 'pypdf'", "VALIDATION_ERROR")])
def test_only_an_import_that_found_no_memory_counts_as_the_limit(monkeypatch, message, code):
    """What the process that reads the file answers when a library cannot be loaded: nothing at the limit, which `_apart` then names, or that the file cannot be read."""
    def load(path):
        raise ImportError(message)
    monkeypatch.setitem(document._READ, "pdf", load)
    monkeypatch.setattr(document.sys, "argv", ["-c", json.dumps(["file.pdf", "pdf", {}])])
    monkeypatch.setattr("resource.setrlimit", lambda *_: None)  # not for the process of the tests
    monkeypatch.setattr(document.sys, "stdout", out := io.StringIO())
    level = logging.root.manager.disable
    try:
        document.child()
    finally:
        logging.disable(level)
    assert (json.loads(out.getvalue())["error"][0] if out.getvalue() else "LIMIT_REACHED") == code


def test_a_page_that_cannot_be_read_keeps_its_number(tmp_path, monkeypatch):
    whole = pdf(["The first page has a text of its own.", "The second page is broken.", "The third page has a text of its own."])
    at = whole.index(b"stream\n", whole.index(b"endstream") + 10) + 7
    segments, meta, _ = read(tmp_path, whole[:at] + b"\xff" * 20 + whole[at + 20:], ".pdf")
    assert [s["locator"]["page"] for s in segments] == [1, 3] and meta["pages"] == 3 and meta["empty_pages"] == 1


def locked_with(user: str, how: str) -> bytes:
    import io
    from pypdf import PdfReader, PdfWriter
    out = io.BytesIO()
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(LINE))))
    w.encrypt(user, "the owner", algorithm=how)
    w.write(out)
    return out.getvalue()


@pytest.mark.parametrize("how", ["RC4-128", "AES-128", "AES-256"])
def test_a_pdf_with_a_password_says_so_and_one_that_only_forbids_to_change_it_opens(tmp_path, how):
    got = refused(tmp_path, locked_with("a password", how), ".pdf")
    assert got.code == "UNSUPPORTED" and "password" in got.message
    assert [s["text"] for s in read(tmp_path, locked_with("", how), ".pdf")[0]] == LINE


def test_scanned_pages_are_read_from_what_the_ocr_has_written(tmp_path, monkeypatch):
    """`ocrmypdf` is a stand-in here; its result is read like every other PDF."""
    tools = tmp_path / "bin"
    tools.mkdir()
    (tmp_path / "result.pdf").write_bytes(pdf(["This is what the scanned page says, in fifty characters or more.", LINE[0] * 2]))
    (tools / "ocrmypdf").write_text(f"#!/bin/sh\nfor last; do :; done\ncp {tmp_path}/result.pdf \"$last\"\n")
    (tools / "ocrmypdf").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    f = tmp_path / "scan.pdf"
    f.write_bytes(pdf(["", LINE[0] * 2]))
    segments, meta, _ = document.read_file(f)
    assert segments[0]["text"].startswith("This is what the scanned page says") and segments[0]["locator"] == {"page": 1} and meta["ocr_pages"] == 1
    (tmp_path / "result.pdf").write_bytes(b"broken")
    assert [s["locator"]["page"] for s in document.read_file(f)[0]] == [2], "a broken result changes nothing"


# --- Word documents and pages ----------------------------------------------------------------------------------------------------------------

def test_a_word_document_that_unpacks_to_more_than_fsh_reads(tmp_path, monkeypatch):
    import docx
    d = docx.Document()
    d.add_paragraph(said("A rule"))
    d.save(tmp_path / "good.docx")
    good = (tmp_path / "good.docx").read_bytes()
    assert read(tmp_path, good, ".docx")[0][0]["text"] == said("A rule")
    monkeypatch.setattr(document, "PART", 1000)
    assert refused(tmp_path, good, ".docx").code == "LIMIT_REACHED"
    assert refused(tmp_path, b"PK\x03\x04 broken", ".docx").code == "VALIDATION_ERROR"


def test_a_page_with_a_hundred_thousand_levels_ends_in_an_error_or_a_text(tmp_path):
    body = b"<div>" * 100_000 + said("Deep").encode()
    try:
        assert read(tmp_path, body, ".html")[0]
    except CliError as e:
        assert e.code in ("VALIDATION_ERROR", "LIMIT_REACHED")
