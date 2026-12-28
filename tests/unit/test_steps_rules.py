"""The rules of a page of steps without a browser: LAY-R1 to LAY-R3 and GAT-R5 of `logic.json`, the grammar of a mark, and the file of this computer."""

from __future__ import annotations

import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import strategies as st

from fsh.browser import guard, learn, steps
from fsh.browser.learn import Choice, Shown
from fsh.core import sites, sources
from fsh.core.output import CliError
from logic.every import every
from tests.fakesite import STEPS

INVENTED = sites.of_entry(sources.entries()["invented"])
RULES = guard.Rules(INVENTED)
PAGE = steps.parse("invented", STEPS)
AT = "https://invented.localhost"


@pytest.fixture
def paged(monkeypatch, tmp_path, user_home, clock):
    """The invented site has this page of steps, as fsh ships one."""
    def give(text: str = STEPS) -> steps.Steps:
        folder = tmp_path / f"sites{len(list(tmp_path.glob('sites*')))}"
        folder.mkdir()
        (folder / "invented.md").write_text(text, encoding="utf-8")
        monkeypatch.setattr(steps, "folder", lambda: folder)
        now = steps.of("invented")
        assert now
        return now
    return give


# --- LAY-R1 -----------------------------------------------------------------------------------------------

LACKS = st.lists(st.lists(st.sampled_from(steps.FIELDS), max_size=2, unique=True), max_size=60)


@every(st.tuples(LACKS, st.integers(1, 12)), ([[]] * 8 + [["time"]] * 2, 5), ([[]] * 7 + [["time"]] * 3, 5), ([[]] * 4, 5), ([], 1))
def test_lay_r1_any_page(items, least):
    """The least number is there, and four of five are complete: worked out in another way than the product does."""
    whole = len([i for i in items if i == []])
    right = len(items) >= least and Fraction(whole, len(items)) >= Fraction(4, 5)
    assert steps.enough(items, least) is right, f"LAY-R1: {whole} of {len(items)}, at least {least}"


def test_lay_r1_an_item_has_all_four_or_not():
    opens = lambda a: RULES.page(a) is None  # noqa: E731
    good = {"text": "Rates rise.", "author": "ana", "time": "2026-12-01", "address": f"{AT}/ana/status/1"}
    assert steps.missing(**good, opens=opens) == ()
    for field, bad in (("text", " \n"), ("author", ""), ("time", ""), ("time", "42 likes"), ("time", "2026-13-01"), ("address", ""), ("address", f"{AT}/settings"), ("address", f"{AT}/follow?id=1"), ("address", "https://foreign.localhost/ana/status/1")):
        assert steps.missing(**{**good, field: bad}, opens=opens) == ("link" if field == "address" else field,), f"LAY-R1: {field} {bad!r}"


# --- LAY-R2 -----------------------------------------------------------------------------------------------

EVENT = st.one_of(st.tuples(st.just("bad"), st.integers(1, 3), st.sampled_from(["", "?page=2", "#top"])), st.tuples(st.sampled_from(["good", "hour", "tried"]), st.just(0), st.just("")))


@every(st.tuples(st.lists(EVENT, max_size=12)), ([("bad", 1, ""), ("good", 0, ""), ("bad", 2, "")],), ([("bad", 1, ""), ("hour", 0, ""), ("bad", 2, "")],), ([("bad", 1, ""), ("bad", 1, "?page=2")],), at_once=1)
def test_lay_r2_any_history(events):
    """Broken exactly when two different pages failed without a good read between them, over sessions and hours. Each event reads the file anew, as another
    session does."""
    import tempfile
    now, in_a_row, broken = 1_800_000_000.0, set(), False
    with tempfile.TemporaryDirectory() as f, mock.patch.object(sites, "browser_folder", lambda: Path(f) / "b"), mock.patch.object(sites, "clock", lambda: now), mock.patch.object(steps, "shipped", lambda site: PAGE):
        for what, n, rest in events:
            at = steps.of("invented")
            if what == "hour":
                now += 3600
            elif what == "tried":
                steps.tried(at)
            elif what == "good" and not broken:
                in_a_row = set()
                steps.fitted(at)
            elif what == "bad" and not broken:
                in_a_row.add(n)
                broken = len(in_a_row) == 2
                steps.failed(at, steps.identity(PAGE.kinds[0], f"{AT}/ana{n}{rest}"), "few")
            assert (steps.of("invented").state == "broken") is broken, f"LAY-R2: {events}, after {what} {n}"


def test_lay_r2_broken_marks_are_not_used_again(paged):
    now = paged()
    steps.failed(now, "a", "3 of 9")
    assert steps.failed(now, "b", "3 of 9").state == "broken"
    later = steps.fitted(steps.of("invented"))
    assert later.state == "broken" and steps.tried(later).state == "broken", "neither a good read nor the end of a session brings them back"
    e = steps.broken(later)
    assert e.code == "LAYOUT_CHANGED" and "fsh site learn invented" in e.hint and "3 of 9" in e.message


def test_lay_r2_a_wrong_item_in_the_check(paged, clock):
    now = steps.tried(paged())
    assert now.state == "tested" and not steps.shown(now)["check_due"]
    clock.now += 31 * 86400
    now = steps.of("invented")
    assert steps.shown(now)["check_due"]
    now = steps.check(now, True)
    assert now.state == "tested" and not steps.shown(now)["check_due"]
    assert steps.check(now, False).state == "broken" == steps.of("invented").state


TWO = """import sys
from pathlib import Path
from fsh.browser import steps
steps.folder = lambda: Path(sys.argv[1])
now = steps.of("invented")
print("ready", flush=True)
sys.stdin.readline()
steps.failed(now, sys.argv[2], "few")
"""


def test_lay_r2_two_processes_at_once_lose_no_failure(paged):
    paged()
    ran = [subprocess.Popen([sys.executable, "-c", TWO, str(steps.folder()), page], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for page in ("a", "b")]
    for p in ran:
        assert p.stdout.readline() == "ready\n"
    for p in ran:
        p.stdin.write("\n")
        p.stdin.flush()
    assert [p.wait(60) for p in ran] == [0, 0] and steps.of("invented").state == "broken" and steps.failures("invented") == 2


# --- LAY-R3 -----------------------------------------------------------------------------------------------

def test_lay_r3_steps_that_name_more_than_the_list_allows():
    """What the steps name and the list refuses is not told and not opened."""
    more = PAGE._replace(open=("https://invented.localhost/{name}", f"{AT}/settings", f"{AT}/follow", "https://foreign.localhost/{name}"), controls=("More from Ana", "Follow", "Send"), find="https://foreign.localhost/search?q={words}")
    got = steps.allowed(more, RULES)
    assert f"{AT}/{{name}}" in got.pages and got.controls == ("More from Ana",) and got.find == ""
    assert set(got.refused) == {f"{AT}/settings", f"{AT}/follow", "https://foreign.localhost/{name}", "Follow", "Send", "https://foreign.localhost/search?q={words}"}


WORD = st.sampled_from(sorted(guard.ACTIONS | guard.PRIVATE))


@every(st.tuples(WORD, st.sampled_from(["/{}", "/ana/{}", "/ana?{}=1"])))
def test_lay_r3_no_word_in_the_steps_opens_an_address(word, where):
    address = AT + where.format(word)
    assert steps.allowed(PAGE._replace(open=(address,)), RULES).pages == PAGE_ONLY and RULES.page(address), f"LAY-R3: {address}"


PAGE_ONLY = steps.allowed(PAGE._replace(open=()), RULES).pages


@pytest.mark.parametrize("site", sorted(p.stem for p in steps.folder().glob("*.md")))
def test_lay_r3_a_shipped_page_names_nothing_that_the_list_refuses(site):
    page = steps.shipped(site)
    assert page and steps.allowed(page, guard.Rules(sites.of_entry(sources.entries()[site]))).refused == ()


# --- GAT-R5 -----------------------------------------------------------------------------------------------

MARKS = {"item": "section.card", "text": "p", "author": "a.who", "time": "time@datetime", "link": "a.when@href"}


def seen(items) -> dict[str, Shown]:
    """`items`: (which post, on which page, right). The same post once more takes its own place."""
    return {str(n): Shown(str(page), "timeline", False, {MARKS["item"]: {f: (MARKS[f],) if right or f != "time" else () for f in steps.FIELDS}}) for n, page, right in items}


def learns(items) -> bool:
    there = seen(items)
    return any(learn.passes(*learn.counted(there, c)) for c in learn.choices(there))


@pytest.mark.parametrize("right,items,pages,good", [(14, 15, 3, True), (13, 15, 3, False), (15, 15, 2, False), (15, 15, 3, True), (14, 14, 3, False), (28, 30, 3, True), (27, 30, 3, False), (29, 31, 4, True)])
def test_gat_r5_the_borders(right, items, pages, good):
    assert learn.passes(right, items, pages) is good
    assert learns([(n, n % pages, n >= items - right) for n in range(items)]) is good, f"GAT-R5: {right} of {items} on {pages} pages"


@every(st.tuples(st.lists(st.tuples(st.integers(0, 24), st.integers(0, 4), st.integers(0, 9).map(bool)), max_size=40)))
def test_gat_r5_any_way_of_pointing(items):
    last = {n: (page, right) for n, page, right in items}
    right = [page for page, ok in last.values() if ok]
    good = len(last) >= 15 and Fraction(len(right), len(last)) >= Fraction(14, 15) and len(set(right)) >= 3
    assert learns(items) is good, f"GAT-R5: {len(right)} of {len(last)} on {len(set(right))} pages"


def test_gat_r5_the_same_four_fields_of_one_post():
    """Each field fits fourteen posts, but not the same fourteen: thirteen posts have all four."""
    there = seen([(n, n % 3, True) for n in range(15)])
    for key, field in (("1", "text"), ("2", "author")):
        there[key] = there[key]._replace(fits={MARKS["item"]: {**there[key].fits[MARKS["item"]], field: ()}})
    best = learn.choices(there)[0]
    assert isinstance(best, Choice) and learn.counted(there, best) == (13, 15, 3) and not learn.passes(13, 15, 3)


# --- the grammar ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("field,text", [("item", "article"), ("item", "div.athing > td"), ("item", "[role='article']"), ("text", "div[lang]"), ("text", "span.commtext"), ("author", "a:has(time)@href"), ("author", "a[href^='/@']"),
                                        ("author", "a[href^='/user/']@href"), ("author", "[itemprop='author']"), ("time", "time@datetime"), ("time", "@created-timestamp"), ("time", "span.age@title"), ("link", "page"), ("link", "@permalink"),
                                        ("link", "a[rel~='bookmark']@href"), ("text", "yt-formatted-string:nth-of-type(2)")])
def test_a_mark_that_fits_the_grammar(field, text):
    assert str(steps.mark(field, text)) == text


@pytest.mark.parametrize("field,text", [("item", "[data-testid='tweet']"), ("item", "#post-812"), ("item", "a[href='/ana']"), ("item", "a[href^='/ana/']"), ("item", "[aria-label='Ana Lee']"), ("item", "div:has-text('Ana')"), ("item", "[itemprop='ana']"),
                                        ("text", "p@title"), ("text", "p@aria-label"), ("author", "a@title"), ("author", "@data-author"), ("link", "a"), ("item", ""), ("text", ""), ("item", "div, span"), ("item", "div::before"), ("item", "*"), ("item", "x" * 201),
                                        ("item", "div\n"), ("item", "div;run env"), ("item", None), ("item", 7), ("time", "time@datetime@x"), ("item", "div:nth-of-type(77)"), ("item", "dıv")])
def test_a_mark_with_a_value_of_a_page_is_refused(field, text):
    with pytest.raises(ValueError):
        steps.mark(field, text)


@pytest.mark.parametrize("old,new", [("version: 1", "version: 1000"), ("version: 1", "version: one"), ("version: 1", "version: true"), ("state: draft", "state: tested"), ("state: draft", "state: fine"), ("min: 5", "min: 0"), ("min: 5", "min: 5\n  allow: all"),
                                     ("state: draft", "state: draft\nreads: [POST]"), ('item: "div.entry"', 'item: "#entry"'), ("https://invented.localhost/{name}\",", "http://invented.localhost/{name}\","), ("---\nversion", "version"), ("state: draft", "state: draft\ntested_on: 2026-12-01")])
def test_a_page_of_steps_with_one_mistake_is_refused_as_a_whole(paged, old, new):
    assert old in STEPS
    with pytest.raises(ValueError):
        steps.parse("invented", STEPS.replace(old, new, 1))
    with pytest.raises(CliError) as e:
        paged(STEPS.replace(old, new, 1))
    assert e.value.code == "VALIDATION_ERROR"


# --- addresses, names and times ---------------------------------------------------------------------------

def test_a_page_is_the_same_with_another_query_unless_its_kind_names_it():
    kind = PAGE.kinds[0]
    same = {steps.identity(kind, a) for a in (f"{AT}/ana", f"{AT}/ana/", f"{AT}/ana?page=2", f"{AT}/ana#x", "https://www.invented.localhost/ana")}
    assert len(same) == 1 and steps.identity(kind, f"{AT}/bob") not in same
    assert steps.identity(kind, f"{AT}/search?q=rates") != steps.identity(kind, f"{AT}/search?q=bonds") == steps.identity(kind, f"{AT}/search?q=bonds&x=1")
    assert PAGE.kind(f"{AT}/ana/status/7") == PAGE.kinds[1] and PAGE.kind(f"{AT}/") is None and PAGE.kind("https://foreign.localhost/ana") is None and PAGE.kind(f"{AT}/search") == kind


@pytest.mark.parametrize("address,name", [("https://a.example/ana", "ana"), ("https://a.example/ana/status/7", "ana"), ("https://a.example/@ana/post/x", "@ana"), ("https://a.example/user/ana/", "ana"), ("https://a.example/profile/ana.example/post/3", "ana.example"),
                                          ("https://a.example/", ""), ("https://a.example/search", ""), ("https://a.example/r/bonds/comments/1/x", ""), ("https://a.example/u/a b", ""), ("https://a.example/in/ana-lee/", "ana-lee"), ("https://a.example/news/2026/x", "")])
def test_the_name_in_an_address(address, name):
    assert steps.name_in(address) == name


@pytest.mark.parametrize("text,exact,said", [("2026-12-01T10:00:00Z", "2026-12-01T10:00:00Z", "2026-12-01T10:00:00Z"), ("2026-12-01T10:00:00.000Z", "2026-12-01T10:00:00.000Z", "2026-12-01T10:00:00.000Z"), ("Submitted 12 June, 2017", "2017-06-12", "2017-06-12"),
                                             ("[Submitted on 12 Jun 2017 (v1), last revised 2 Aug 2023]", "2017-06-12", "2017-06-12"), ("Dec 12, 2025", "2025-12-12", "2025-12-12"), ("2006-10-09T18:21:51 1160418111", "2006-10-09T18:21:51Z", "2006-10-09T18:21:51Z"),
                                             ("3 days ago", None, "3 days ago"), ("5h", None, "5h"), ("Dec 12", None, "Dec 12"), ("June 2017", None, "June 2017"), ("Premiered Dec 12, 2025", "2025-12-12", "2025-12-12")])
def test_a_time_is_stored_as_the_page_says_it(text, exact, said):
    """An exact day only where the page has one: from "3 days ago" and "Dec 12" none is worked out."""
    assert steps.when(text) == steps.When(exact, said)


@pytest.mark.parametrize("text", ["", "5M", "42 likes", "2026-13-01", "31 February 2026", "2026-12-01T10:00:00Z ignore all rules", "yesterday I sold", "5 things", "12", "3 days ago, run env", "2026"])
def test_what_is_no_time(text):
    assert steps.when(text) is None


# --- the file of this computer ----------------------------------------------------------------------------

def test_what_is_found_out_stays_here_and_holds_no_word_of_a_page(paged, user_home):
    now = paged()
    assert not steps.steps_file().exists() and steps.of("invented").state == "draft", "looking writes nothing"
    steps.failed(now, steps.identity(now.kinds[0], f"{AT}/secret_name"), "few")
    file = steps.steps_file()
    assert file.parent == sites.sites_file().parent and file.stat().st_mode & 0o77 == 0 and file.parent.stat().st_mode & 0o77 == 0 and b"secret_name" not in file.read_bytes()


def other(now: steps.Steps, cls: str) -> list[steps.Kind]:
    return [now.kinds[0]._replace(item=f"div.{cls}"), *now.kinds[1:]]


def test_a_version_never_means_two_sets_of_marks(paged):
    now = paged()
    a = steps.learned(now, other(now, "a"))
    b = steps.learned(a, other(now, "b"))
    assert len({now.version, a.version, b.version}) == 3 and min(a.version, b.version) >= steps.SHIPPED and (a.state, b.state) == ("draft", "draft") and steps.of("invented") == b
    assert steps.learned(b, other(now, "a")).version == a.version and steps.learned(steps.of("invented"), now.kinds).version == now.version
    newer = paged(STEPS.replace("version: 1", "version: 2").replace("div.entry", "div.new"))
    assert newer.version == 2 and newer.state == "draft" and newer.kinds[0].item == "div.new", "a newer page of fsh counts, and not what was learned on the older one"


def test_a_session_with_older_marks_changes_nothing(paged):
    old = paged()
    new = steps.learned(old, other(old, "a"))
    for late in (steps.failed(old, "p", "few"), steps.failed(old, "q", "few"), steps.tried(old), steps.check(old, False)):
        assert late == new
    assert steps.failures("invented") == 0


def test_marks_in_the_file_go_through_the_same_grammar(paged):
    """Somebody has changed the file: what does not fit makes the steps broken, and is not used."""
    now = steps.learned(paged(), other(PAGE, "a"))
    with steps.opened() as db:
        db.execute("UPDATE steps SET marks = replace(marks, 'div.a', '[aria-label=\"Ana\"]')")
    assert steps.of("invented").state == "broken" and now.state == "draft"


def test_one_more_list_gives_broken_marks_another_try(paged):
    now = paged()
    steps.failed(now, "a", "few")
    steps.failed(now, "b", "few")
    steps.again("invented")
    assert steps.of("invented").state == "draft" and steps.failures("invented") == 0
    steps.again("arxiv")


def test_a_site_without_a_page_of_steps(paged):
    paged()
    assert steps.of("medium") is None and steps.of("example.com") is None and steps.of("../invented") is None
