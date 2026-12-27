"""Documents for the tests, written byte by byte with the standard library: all names and texts are invented. `tests/fixtures/documents/epub.json` holds
what the reader before FSH-10 made of `BOOKS` and `OTHER_ORDER`, and `pdf.json` which text the old library found on which page of `PAPERS`. Both were
recorded before these libraries went, and are never written again from newer code."""

from __future__ import annotations

import io
import zipfile
import zlib
from pathlib import Path

CONTAINER = '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="{}" media-type="application/oebps-package+xml"/></rootfiles></container>'
XHTML = '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>{}</title><style>p {{ color: red }}</style></head><body>{}</body></html>'
TYPES = {"xhtml": "application/xhtml+xml", "html": "application/xhtml+xml", "ncx": "application/x-dtbncx+xml", "css": "text/css", "png": "image/png"}


def packed(parts: dict[str, bytes | str], first: str | None = None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if first:
            z.writestr(zipfile.ZipInfo("mimetype"), first)
        for name, body in parts.items():
            z.writestr(zipfile.ZipInfo(name), body, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def epub(chapters: list[tuple[str, str]], *, spine: list[str] | None = None, folder: str = "OEBPS", title: str = "Trading Book", author: str = "Jane Writer", titles: dict[str, str] | None = None,
         properties: dict[str, str] | None = None, hrefs: dict[str, str] | None = None, more: dict[str, bytes | str] | None = None, opf: str | None = None) -> bytes:
    """`chapters`: (name in the folder, the body, or the whole page when it starts with `<?xml`), in the order of the manifest. `spine`: another order."""
    at = f"{folder}/" if folder else ""
    names = [n for n, _ in chapters]
    ids = {n: f"item{i}" for i, n in enumerate(names)}
    item = lambda n: f'<item id="{ids[n]}" href="{(hrefs or {}).get(n, n)}" media-type="{TYPES[n.rsplit(".", 1)[-1]]}"' + (f' properties="{properties[n]}"' if properties and n in properties else "") + "/>"
    package = opf or (f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                      f'<dc:identifier id="uid">urn:x</dc:identifier><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language></metadata>'
                      f'<manifest>{"".join(map(item, names))}</manifest><spine>{"".join(f"""<itemref idref="{ids[n]}"/>""" for n in (names if spine is None else spine))}</spine></package>')
    pages = {f"{at}{n}": body if body.startswith("<?xml") else XHTML.format((titles or {}).get(n, ""), body) for n, body in chapters}
    return packed({"META-INF/container.xml": CONTAINER.format(f"{at}content.opf"), f"{at}content.opf": package, **pages, **(more or {})}, "application/epub+zip")


def said(what: str, times: int = 1) -> str:
    return " ".join([f"{what} is a sentence that is long enough to be a paragraph of its own in this invented book."] * times)


NAV = '<nav epub:type="toc"><h1>Contents</h1><ol><li><a href="one.xhtml">The first chapter of this invented book</a></li><li><a href="two.xhtml">The second chapter of this invented book</a></li></ol></nav>'
BOOKS: dict[str, bytes] = {
    "two chapters and a table of contents": epub([("nav.xhtml", NAV), ("one.xhtml", f"<h1>Entries</h1><p>{said('Buying the breakout')}</p><p>Wait for the close.</p><p>{said('Volume')}</p>"),
                                                  ("two.xhtml", f"<h2>Exits</h2><p>{said('Selling a third')}</p><p>{said('The rest')}</p>")], properties={"nav.xhtml": "nav"}, titles={"one.xhtml": "Entries", "two.xhtml": "Exits"}),
    "no heading, a title in the head, a name with a space": epub([("chapter 1.xhtml", f"<p>{said('Risk', 2)}</p>"), ("text/chapter-2.html", f"<div><div><p>{said('Size')}</p></div></div>")],
                                                                  hrefs={"chapter 1.xhtml": "chapter%201.xhtml"}, titles={"chapter 1.xhtml": "A title in the head", "text/chapter-2.html": "Another title"}, folder=""),
    "marks of every kind": epub([("one.xhtml", f"<h1>Risk &amp; <em>reward</em></h1><p>Caf&#233; costs 3&nbsp;&euro; &lt;b&gt; and {said('an ampersand')}</p><ul><li>{said('The first point')}</li><li>{said('The second point')}</li></ul>"
                                  f"<table><tr><th>Setup</th><th>Exit</th></tr><tr><td>{said('Breakout')}</td><td>ma_10</td></tr></table><blockquote><p>{said('A quote')}</p></blockquote><pre>a = 1\nb = 2</pre>"
                                  f'<p>See <a href="https://example.com/a">the page</a> and <img src="a.png" alt="a chart"/> <b>bold</b><br/>new line. {said("This")}</p><script>var x = 1;</script><h2>A second heading</h2><p>{said("After it")}</p><!-- a comment -->')]),
    "greek, chinese and an emoji": epub([("one.xhtml", f"<h1>Σύνοψη 总结 📈</h1><p>Η θέση είναι μικρή. {said('Το μέγεθος')}</p><p>仓位管理是关键。{said('仓位')}</p>")], title="Σύνοψη", author="Ζoë Ü. 李"),
    "an empty chapter and one with only a picture": epub([("cover.xhtml", '<img src="a.png" alt=""/>'), ("empty.xhtml", ""), ("one.xhtml", f"<h1>Real</h1><p>{said('The only text')}</p>")]),
    "text beside the paragraphs": epub([("one.xhtml", f"{said('Text without an element')}<h3>Deep <span>heading</span></h3>tail {said('More text')}<p>{said('A paragraph')}</p>{said('The end')}")]),
    "a chapter beyond the spine": epub([("one.xhtml", f"<h1>One</h1><p>{said('First')}</p>"), ("two.xhtml", f"<h1>Two</h1><p>{said('Second')}</p>"), ("notes.xhtml", f"<h1>Notes</h1><p>{said('A note')}</p>")], spine=["one.xhtml", "two.xhtml"]),
}
OTHER_ORDER = epub([("two.xhtml", f"<h1>Two</h1><p>{said('Second')}</p>"), ("one.xhtml", f"<h1>One</h1><p>{said('First')}</p>")], spine=["one.xhtml", "two.xhtml"])


# --- PDF ------------------------------------------------------------------------------------------------------------------------------

def pdf(pages: list[str], *, info: dict[str, str] | None = None, count: int | None = None, kids: str | None = None, content: bytes | None = None, trailer: str = "", more: list[bytes] | None = None, end: bool = True) -> bytes:
    """One line of text for each line of a page. `count` and `kids`: what the page tree says of itself; `content`: this stream (with its dictionary) for each page."""
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
                            ("<< " + " ".join(f"/{k} ({v})" for k, v in (info or {}).items()) + " >>").encode("latin-1")]
    at = []
    for text in pages:
        lines = " ".join(f"({line.replace(chr(92), chr(92) * 2).replace('(', chr(92) + '(').replace(')', chr(92) + ')')}) Tj 0 -14 Td" for line in text.split("\n") if line)
        stream = zlib.compress(f"BT /F1 11 Tf 72 720 Td {lines} ET".encode("cp1252"))
        objects += [content or b"<< /Length %d /Filter /FlateDecode >>\nstream\n%b\nendstream" % (len(stream), stream),
                    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>" % (len(objects) + 1)]
        at.append(len(objects))
    objects[1] = f"<< /Type /Pages /Kids [{kids if kids is not None else ' '.join(f'{n} 0 R' for n in at)}] /Count {len(pages) if count is None else count} >>".encode()
    objects += more or []
    out, places = bytearray(b"%PDF-1.7\n"), []
    for n, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%b\nendobj\n" % (n, body)
    if not end:
        return bytes(out)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % p for p in places)
    return bytes(out + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info 4 0 R {trailer} >>\nstartxref\n{start}\n%%EOF\n".encode())


def bomb(size: int = 2 * 1024 ** 3) -> bytes:
    """A stream of some megabytes that unpacks to `size` bytes, packed twice."""
    press, out = zlib.compressobj(9), bytearray()
    for _ in range(size // 2 ** 24):
        out += press.compress(b" " * 2 ** 24)
    twice = zlib.compress(bytes(out + press.flush()), 9)
    return b"<< /Length %d /Filter [/FlateDecode /FlateDecode] >>\nstream\n%b\nendstream" % (len(twice), twice)


PAPERS: dict[str, bytes] = {
    "three pages, the second is empty": pdf(["Chapter one: position sizing keeps you alive in drawdowns.\nIt comes before every entry.", "", "Chapter two: never average down on a losing trade."],
                                            info={"Title": "Sizing", "Author": "A. Author", "Producer": "a test"}),
    "accents and signs": pdf(["Caf\u00e9 (na\u00efve) costs 3 \u20ac \u2013 50 % of the \\ account."]),
    "one page": pdf(["Only one line."]),
}
