"""FGT-R1 of `logic.json`: after `fsh forget` no word of the text is left in the file, and the item is not read again. It runs only on databases that a
test makes. Every person, text and address here is invented."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh.core import config, content, forget, migrations, persons, platform, queue, runs, seen
from fsh.core.db import connect
from fsh.core.output import CliError
from logic.every import every
from tests.conftest import old_database
from tests.integration import forget_world as world
from tests.integration.forget_world import ITEMS, OTHER, PERSON, SOMEBODY, TEXT, URL

WORD = "zyxquil"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    path = tmp_path_factory.mktemp("built") / "knowledge.db"
    world.build(path).close()
    return path


@pytest.fixture
def home(tmp_path, built, monkeypatch):
    monkeypatch.setenv("FSH_HOME", str(tmp_path))
    shutil.copy(built, tmp_path / "knowledge.db")
    world.files(tmp_path)
    return tmp_path


def times(word: str, path: Path) -> int:
    """How often it stands in the bytes of the database, its log and its shared memory."""
    return sum(p.read_bytes().lower().count(word.lower().encode()) + p.read_bytes().count(word.encode()) for p in path.parent.glob(path.name + "*"))


def indexed(conn: sqlite3.Connection, start: str) -> list[str]:
    """What the word indexes hold, also as a stem or behind the shared beginning of the word before."""
    found = []
    for t in [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE sql LIKE 'CREATE VIRTUAL TABLE%fts5%'")]:
        conn.execute(f"CREATE VIRTUAL TABLE temp.w_{t} USING fts5vocab(main, {t}, row)")
        found += [f"{t}: {r[0]}" for r in conn.execute(f"SELECT term FROM temp.w_{t} WHERE term LIKE ?", (f"{start}%",))]
        conn.execute(f"DROP TABLE temp.w_{t}")
    return found


# --- every place is known -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old", [False, True])
def test_somebody_has_decided_about_every_column(tmp_path, old):
    conn = connect(old_database(tmp_path / "knowledge.db") if old else tmp_path / "knowledge.db")
    migrations.migrate(conn)
    found = {(t, c) for t in forget._tables(conn) for c in forget._columns(conn, t)}
    known = {(t, c) for t, cs in forget.COLUMNS.items() for c in cs if c != "*"}
    assert {k for k in known - found if not k[0].startswith("legacy_")} == set(), "these columns do not exist"
    assert {h for cs in forget.COLUMNS.values() for h in cs.values()} == {"free", "row", "clear", "term", "kept", "fixed"}
    conn.execute("ALTER TABLE lessons ADD COLUMN new_text TEXT")
    with pytest.raises(CliError, match="lessons.new_text"):
        forget._columns(conn, "lessons")
    conn.close()


@pytest.mark.parametrize("kind", ["content", "person"])
def test_fgt_r1_a_unique_word_in_every_column_is_nowhere(home, kind):
    """Lower case, upper case, a sentence, a list, the name of a field, an address, a term of the vocabulary, a stem, and what was deleted before."""
    conn = connect(home / "knowledge.db")
    everywhere = world.places(conn, kind)
    assert len({t for t, _ in everywhere}) > 25
    for i, (table, column) in enumerate(everywhere):
        world.plant(conn, kind, table, column, (WORD, WORD.upper(), WORD.title())[i % 3])
    conn.execute("DELETE FROM lessons")  # a deleted row stays in the file until it is written anew
    assert times(WORD, home / "knowledge.db") > len(everywhere) and indexed(conn, WORD[:4])
    done = forget.forget(conn, ITEMS[kind])
    assert indexed(conn, WORD[:4]) == [], "FGT-R1: found in a word index"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == [] and conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    conn.close()
    assert times(WORD, home / "knowledge.db") == 0, "FGT-R1: found in the file"
    assert done["took"]["texts"] >= 1


@pytest.mark.parametrize("kind", ["content", "person"])
def test_what_others_have_stays_as_it_is(home, kind):
    conn = connect(home / "knowledge.db")

    def rows() -> dict[str, set]:
        return {t: {tuple(r) for r in conn.execute(f"SELECT * FROM {t}")} for t in forget._tables(conn)}
    before = rows()
    done = forget.forget(conn, ITEMS[kind])
    after = rows()
    gone = {t: before[t] - after[t] for t in before if before[t] - after[t]}
    for t in ("agent_runs", "knowledge_gaps", "feedback", "lessons", "common_words", "browser_sessions", "budget_usage", "schema_migrations", "vocabulary"):
        assert t not in gone, f"nothing here was the item's: {t} {gone[t]}"
    assert conn.execute("SELECT COUNT(*) FROM persons WHERE id = ?", (SOMEBODY,)).fetchone()[0] == 1
    assert conn.execute("SELECT text FROM content_segments WHERE id IN (2, 4) ORDER BY id").fetchall() != []
    assert [r[0] for r in conn.execute("SELECT quote FROM card_citations WHERE id IN (3, 4) ORDER BY id")] == ["gaps stay open", "Many gaps"]
    cards = {r["id"]: (r["status"], r["claim"]) for r in conn.execute("SELECT id, status, claim FROM knowledge_cards")}
    assert cards[1] == ("retired", forget.GONE) and cards[4] == ("merged", forget.GONE), "without a quote its text goes, and that of a card merged into it"
    assert cards[2][0] == cards[3][0] == "active" and cards[2][1] != forget.GONE, "another quote holds these"
    assert [r[0] for r in conn.execute("SELECT card_id FROM card_suspensions WHERE ended_at IS NULL")] == [1]
    refs = {(r[0], r[1]) for r in conn.execute("SELECT kind, ref FROM embeddings")}
    assert ("card", "3") in refs or kind == "person"
    assert ("card", "1") not in refs and (("segment", "1") in refs) == (kind == "person") and (("person", PERSON) in refs) == (kind == "content")
    if kind == "content":
        assert conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 4 and conn.execute("SELECT parent_content_id FROM contents WHERE id = ?", (OTHER,)).fetchone()[0] is None
        assert {r[0] for r in conn.execute("SELECT id FROM contents")} == {OTHER, "x:1", "x:2"}, "the copy under another address goes, too"
        assert not (home / "raw/web/essay.json").exists() and not (home / f"records/web/{TEXT[4:]}.json").exists() and (home / "media/people/ada.png").exists()
    else:
        assert {r[0] for r in conn.execute("SELECT id FROM persons")} == {SOMEBODY, "cleo-invented"}, "and everybody merged into them"
        assert [r[0] for r in conn.execute("SELECT text FROM content_segments WHERE content_id = 'x:2' ORDER BY seq")] == ["What do you buy?", forget.GONE], "their part in the thread of somebody else"
        assert OTHER in done["left_in_texts_of_others"], "it was written with somebody else: listed, not deleted"
        assert not (home / "media/people/ada.png").exists() and (home / "media/people/both.png").exists(), "the other one has the same picture"
        assert json.loads(conn.execute("SELECT candidates_json FROM person_reviews WHERE id = 2").fetchone()[0]) == [{"id": SOMEBODY, "name": "B"}]
    conn.close()


@pytest.mark.parametrize("kind", ["content", "person"])
def test_fgt_r1_what_the_browser_noted_goes_with_its_text(home, kind):
    """`browser_texts`: no row names a forgotten text, neither one that was named nor one of a forgotten person; the rows of other texts stay."""
    conn = connect(home / "knowledge.db")
    before = [r[0] for r in conn.execute("SELECT id FROM contents ORDER BY id")]
    for n, cid in enumerate(before):
        conn.execute("INSERT INTO browser_texts (content_id, site, steps_version, session, read_at) VALUES (?, 'invented', 0, ?, '2026-12-27T00:00:00Z')", (cid, n))
    rows = {r["content_id"]: tuple(r) for r in conn.execute("SELECT * FROM browser_texts")}
    forget.forget(conn, ITEMS[kind])
    left = {r[0] for r in conn.execute("SELECT id FROM contents")}
    assert (TEXT if kind == "content" else "x:1") not in left and OTHER in left and len(rows) == len(before)
    after = {r["content_id"]: tuple(r) for r in conn.execute("SELECT * FROM browser_texts")}
    assert after == {cid: row for cid, row in rows.items() if cid in left}, "FGT-R1: a row of a forgotten text is still there, or one of another text is gone"
    conn.close()


@pytest.mark.parametrize("kind", ["content", "person"])
def test_fgt_r1_a_session_of_an_agent_keeps_no_trace(home, kind):
    """`agent_sessions`: the session stays with its program, its version, its model and its numbers; the id of what is forgotten goes, from the task, too."""
    conn = connect(home / "knowledge.db")
    gone, item = (TEXT if kind == "content" else "x:1"), ITEMS[kind]
    for cid, task in ((gone, f"read {item.id} once more"), (OTHER, "gaps")):
        conn.execute("INSERT INTO agent_sessions (kind, site, content_id, task, program, program_version, model, prompt_version, started_at, items, calls) VALUES ('cards', 'invented', ?, ?, 'claude', '2.1.354', 'm-1', 'abc123', "
                     "'2026-12-27T00:00:00Z', 2, 9)", (cid, task))
    forget.forget(conn, item)
    first, second = (dict(r) for r in conn.execute("SELECT * FROM agent_sessions WHERE id > 1 ORDER BY id"))
    assert first["content_id"] is None and gone not in str(first) and item.id not in str(first), "FGT-R1: a session still names it"
    assert [first[c] for c in ("program", "program_version", "model", "prompt_version", "site", "items", "calls")] == ["claude", "2.1.354", "m-1", "abc123", "invented", 2, 9]
    assert (second["content_id"], second["task"]) == (OTHER, "gaps")
    conn.close()


letters = st.text("abcdefghijklmnopqrstuvwxyzäéøžαд", min_size=6, max_size=12).map(lambda w: "q" + w + "x")


@every(st.tuples(st.sampled_from(["content", "person"]), letters, st.lists(st.integers(0, 10_000), min_size=1, max_size=6), st.sampled_from([str.lower, str.upper, str.title])), at_once=1)
def test_fgt_r1_any_word_anywhere(kind, word, picks, form):
    """Drawn words, also with accents and in other scripts, in a few drawn columns."""
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "knowledge.db"
        shutil.copy(BUILT[0], path)
        with closing(connect(path)) as conn, pytest.MonkeyPatch.context() as env:
            env.setenv("FSH_HOME", folder)
            everywhere = world.places(conn, kind)
            world.plant(conn, kind, "content_segments", "text", word)  # it is a word of the text
            for i in picks:
                world.plant(conn, kind, *everywhere[i % len(everywhere)], form(word))
            forget.forget(conn, ITEMS[kind])
            left = [t for t in forget._tables(conn) for r in conn.execute(f"SELECT * FROM {t}") if any(isinstance(v, str) and forget._plain(word) in forget._plain(v) for v in r)]
            assert left == [], f"FGT-R1: {word} is still in {left} after it was planted in {[everywhere[i % len(everywhere)] for i in picks]}"
        for w in {word, form(word), word.upper()}:
            assert times(w, path) == 0, f"FGT-R1: {w} is still in the file"


BUILT: list[Path] = []


@pytest.fixture(autouse=True)
def _built(built):
    BUILT[:] = [built]


# --- not read again -------------------------------------------------------------------------------------------------------

def record(cid: str, **more) -> dict:
    return platform.content_record(cid, cid.split(":")[0], "article", **{"fetch_method": "test", "segments": [{"kind": "paragraph", "text": "Prices close most opening gaps.", "locator": {"para": 0}}], **more})


def refused(call, *args, **kw) -> bool:
    try:
        call(*args, **kw)
    except CliError as e:
        assert e.code == "GONE", e
        return True
    return False


def test_fgt_r1_a_text_is_not_read_again(home):
    conn = connect(home / "knowledge.db")
    forget.forget(conn, ITEMS["content"])
    run = runs.start_run(conn, "t", "g", "manual", "none")
    assert refused(content.add_content, conn, record(TEXT), run) and refused(content.add_content, conn, record("web:copy"), run), "FGT-R1: read again"
    assert refused(content.add_content, conn, record("rss:else", url=URL + "/?utm_source=x#top"), run), "FGT-R1: the same address through another reader"
    assert refused(queue.add, conn, {"target": URL, "target_kind": "url", "platform": "web", "origin": "mention"}, run) and refused(queue.add, conn, {"target": TEXT, "target_kind": "content", "origin": "mention"}, run)
    assert refused(seen.set_status, conn, TEXT, "fetched", run) and refused(seen.set_status, conn, "web:x", "seen", run, url=URL)
    assert seen.mark_seen(conn, "web", [{"id": TEXT, "ref": URL, "title": "An essay"}, {"id": "web:new", "ref": "https://pages.example/new", "title": "New"}], run) == 1
    assert [r[0] for r in conn.execute("SELECT id FROM contents WHERE id IN (?, 'web:copy', 'rss:else')", (TEXT,))] == [] and conn.execute("SELECT 1 FROM seen_items WHERE key = ?", (TEXT,)).fetchone() is None
    assert content.add_content(conn, record("web:new", url="https://pages.example/essay-two"), run)["status"] == "created", "others are"
    conn.close()


def test_fgt_r1_a_person_does_not_come_back(home):
    conn = connect(home / "knowledge.db")
    forget.forget(conn, ITEMS["person"])
    run = runs.start_run(conn, "t", "g", "manual", "none")
    ada = {"id": PERSON, "canonical_name": "Ada Example"}
    assert refused(persons.upsert, conn, ada, run) and refused(persons.upsert, conn, {**ada, "id": "somebody", "canonical_name": "Example, Ada"}, run), "FGT-R1: the name alone"
    assert refused(persons.upsert, conn, {"id": "who", "canonical_name": "Who Ever", "aliases": [{"alias": "@AdaExample", "platform": "twitter"}]}, run), "FGT-R1: the account"
    namesake = persons.upsert(conn, {**ada, "aliases": [{"alias": "another_ada", "platform": "x"}]}, run)
    assert namesake["status"] == "created" and namesake["id"] == f"{PERSON}-2", "somebody else with this name has an account that tells them apart"
    assert refused(persons.alias_add, conn, SOMEBODY, "adaexample", "x", run) and refused(persons.link_add, conn, {"person_id": SOMEBODY, "url": "https://x.com/adaexample", "kind": "social", "evidence": "e"}, run)
    assert refused(persons.link_add, conn, {"person_id": SOMEBODY, "url": "http://www.ada.example/", "kind": "website", "evidence": "e"}, run)
    assert refused(persons.match, conn, run, given=[{"content_id": "x:2", "role": "guest", "name": "Ada Example"}], make=True)
    assert refused(content.upsert_source, conn, {"id": "x:user:adaexample"}) and refused(queue.add, conn, {"target": "@adaexample", "target_kind": "handle", "platform": "x", "origin": "mention"}, run)
    assert refused(queue.add, conn, {"target": PERSON, "target_kind": "person", "origin": "mention"}, run)
    assert refused(content.add_content, conn, record("x:9", author={"handle": "adaexample"}), run), "FGT-R1: a new text of theirs"
    thread = record("x:2", segments=[{"kind": "post", "text": "What do you buy?", "locator": {"comment_id": "a"}, "author": {"handle": "bensample"}}, {"kind": "post", "text": "Only strength.", "locator": {"comment_id": "b"}, "author": {"handle": "adaexample"}}],
                    extra={"people": [{"role": "account", "platform": "x", "handle": "adaexample", "seq": 1}, {"role": "account", "platform": "x", "handle": "bensample", "seq": 0}]})
    content.add_content(conn, thread, run)
    assert [r[0] for r in conn.execute("SELECT text FROM content_segments WHERE content_id = 'x:2' ORDER BY seq")] == ["What do you buy?", forget.GONE], "FGT-R1: their part in the thread, read again"
    assert conn.execute("SELECT COUNT(*) FROM mentions WHERE said_json LIKE '%adaexample%'").fetchone()[0] == 0
    conn.close()


class Reader(platform.PlatformAdapter):
    platform, capabilities = "web", frozenset({"fetch", "list", "search"})
    asked: list[str] = []

    def fetch(self, item, **opts):
        self.asked.append(item)
        rec = record("web:" + item.rsplit("/", 1)[-1], url=item)
        return {**rec, "raw_path": platform.save_raw("web", rec["id"], "the original")}

    def list(self, source, **opts):
        return {"items": [{"id": TEXT, "ref": URL, "kind": "article", "title": "An essay"}, {"id": "web:new", "ref": "https://pages.example/new", "kind": "article", "title": "New"}], "next_cursor": None}

    def search(self, query, **opts):
        return self.list("")["items"]


@pytest.mark.parametrize("by", ["agent", "owner"])
@pytest.mark.parametrize("names", [{"aliases": [{"alias": "@AdaExample", "platform": "twitter"}]}, {"homepage": "http://www.ada.example/"}, {"canonical_name": "Example, Ada"}], ids=["account", "page", "name"])
def test_fgt_r1_a_person_does_not_come_back_with_the_record_of_an_answer(home, by, names):
    """`review decide --as new --record` stores a person like `person upsert`, so it refuses the same ones."""
    conn = connect(home / "knowledge.db")
    forget.forget(conn, ITEMS["person"])
    run = runs.start_run(conn, "t", "g", "manual", "none")
    asked = persons.match(conn, run, given=[{"content_id": "x:2", "role": "guest", "name": "Ben Sample"}])[0]
    who = {"id": "another-ben", "canonical_name": "Ben Sample"}

    def ask(record):
        return persons.decide(conn, asked["review_id"], "new", "nobody we know", "Ben Sample", record=record, by=by, ground=None if by == "owner" else "not-true", run_id=run)

    def rows():
        return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t}")] for t in forget._tables(conn) if t.startswith(("person", "mention"))}

    before = rows()
    assert refused(persons.upsert, conn, {**who, **names}, run) and refused(ask, {**who, **names}), f"FGT-R1: {names} of a forgotten person came back"
    assert rows() == before, "FGT-R1: a refused answer leaves nothing behind"
    assert ask({**who, "aliases": [{"alias": "another_ben", "platform": "x"}]})["person_id"] == "another-ben", "somebody else gets their record"
    conn.close()


def test_fgt_r1_no_reader_asks_for_it_or_shows_it(home, capsys):
    conn = connect(home / "knowledge.db")
    forget.forget(conn, ITEMS["content"])
    conn.execute("INSERT INTO forgotten (mark, kind) VALUES (?, 'content')", (forget._marks(conn, ["content web:hidden"])["content web:hidden"],))
    run = str(runs.start_run(conn, "t", "g", "manual", "none"))
    conn.close()

    def ask(*argv: str) -> dict:
        with pytest.MonkeyPatch.context() as m:
            m.setattr("sys.exit", lambda code=0: None)
            platform.run_platform_cli(Reader(), argv=[*argv, "--run", run])
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert ask("fetch", URL, "--ingest")["error"]["code"] == "GONE" and Reader.asked == [], "FGT-R1: the page was asked for"
    late = ask("fetch", "https://pages.example/hidden", "--ingest")
    assert late["error"]["code"] == "GONE" and not list((home / "raw/web").glob("*hidden*")) and not (home / "records/web/hidden.json").exists(), "FGT-R1: its id was known only after the answer; nothing of it stays"
    for what in (ask("list", "https://pages.example"), ask("search", "gaps")):
        assert [i["id"] for i in what["data"]["items"]] == ["web:new"]
    assert ask("list", "https://pages.example", "--enqueue")["ok"]


def test_the_record_file_is_the_one_that_a_reader_writes(home):
    for cid in (TEXT, "bluesky:at://did:plc:abc/app.bsky.feed.post/3k", "rss:" + "x" * 200):
        platform.write_record(record(cid))
        assert config.resolve_path(forget._record_file(cid)).is_file()


# --- it can stop anywhere ----------------------------------------------------------------------------------------------------

STEPS = ("before the commit", "out of the tables", "files deleted", "indexes built", "written anew", "note deleted")


def in_a_child(work) -> int:
    """Run it in a process that dies without cleaning up, as in a crash."""
    pid = os.fork()
    if pid == 0:
        try:
            work()
        finally:
            os._exit(7)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


@pytest.mark.parametrize("kind", ["content", "person"])
@pytest.mark.parametrize("step", STEPS)
def test_fgt_r1_after_a_crash_nothing_is_gone_or_the_same_command_finishes(home, kind, step):
    with closing(connect(home / "knowledge.db")) as conn:
        for place in world.places(conn, kind):
            if place[1] not in ("raw_path", "path"):  # they name the files that must go
                world.plant(conn, kind, *place, WORD)
        before = conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0]

    def work() -> None:
        conn = connect(home / "knowledge.db")
        forget.forget(conn, ITEMS[kind], at=lambda s: os._exit(9) if s == step else None)
    assert in_a_child(work) == 9
    conn = connect(home / "knowledge.db")
    state = forget.begun(conn, ITEMS[kind])
    if step == STEPS[0]:
        assert state is None and conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0] == before, "nothing is gone"
        assert (home / "raw/web/essay.json").exists() and (home / "media/people/ada.png").exists()
    else:
        assert state is False, f"FGT-R1: it says that it is done after a crash at `{step}`"
        assert refused(content.add_content, conn, record(TEXT if kind == "content" else "x:1"), 1), "FGT-R1: refused from the first moment on"
    forget.forget(conn, ITEMS[kind])
    assert forget.begun(conn, ITEMS[kind]) is True and refused(forget.forget, conn, ITEMS[kind])
    conn.close()
    assert times(WORD, home / "knowledge.db") == 0
    assert not (home / ("raw/web/essay.json" if kind == "content" else "media/people/ada.png")).exists()


def test_fgt_r1_who_reads_or_writes_at_the_same_time_stops_it_and_it_says_so(home):
    conn, other = connect(home / "knowledge.db"), connect(home / "knowledge.db")
    conn.execute("PRAGMA busy_timeout = 50")
    other.execute("BEGIN IMMEDIATE")
    with pytest.raises(CliError, match="nothing was changed") as e:
        forget.forget(conn, ITEMS["content"])
    assert e.value.code == "CONFLICT" and forget.begun(conn, ITEMS["content"]) is None
    other.execute("ROLLBACK")
    other.execute("BEGIN")
    other.execute("SELECT COUNT(*) FROM contents").fetchone()  # this one still sees the text
    with pytest.raises(CliError, match="not finished") as e:
        forget.forget(conn, ITEMS["content"])
    assert e.value.code == "CONFLICT" and forget.begun(conn, ITEMS["content"]) is False, "FGT-R1: it never says `forgotten` while bytes are left"
    other.close()
    assert forget.forget(conn, ITEMS["content"])["forgotten"] == f"content:{TEXT}"
    conn.close()
    assert times("opening gaps", home / "knowledge.db") == 0


def test_fgt_r1_a_full_disk_stops_it_and_the_same_command_finishes(home):
    import resource

    def work() -> None:
        conn = connect(home / "knowledge.db")

        def full(step: str) -> None:
            if step == "indexes built":
                resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536))
        try:
            forget.forget(conn, ITEMS["content"], at=full)
        except CliError as e:
            os._exit(3 if e.code == "CONFLICT" and "not finished" in e.message else 4)
    assert in_a_child(work) == 3
    conn = connect(home / "knowledge.db")
    assert forget.begun(conn, ITEMS["content"]) is False
    forget.forget(conn, ITEMS["content"])
    conn.close()
    assert times("opening gaps", home / "knowledge.db") == 0


# --- copies, marks, words ------------------------------------------------------------------------------------------------------

def test_backups_that_hold_it_are_listed_and_left_alone(home):
    (home / "backups").mkdir()
    shutil.copy(home / "knowledge.db", home / "backups/knowledge-1.db")
    (home / "backups/knowledge-2.db").write_bytes(b"another text")
    (home / "work/3").mkdir(parents=True)
    (home / "work/3/cards.json").write_text(json.dumps([{"content_id": TEXT}]))
    was = (home / "backups/knowledge-1.db").read_bytes()
    conn = connect(home / "knowledge.db")
    done = forget.forget(conn, ITEMS["content"])
    conn.close()
    assert done["backups_that_still_hold_it"] == [str(home / "backups/knowledge-1.db")] and done["files_that_still_hold_it"] == [str(home / "work/3/cards.json")]
    assert (home / "backups/knowledge-1.db").read_bytes() == was


def test_the_mark_names_nobody_and_is_another_one_in_another_database(home, tmp_path):
    conn = connect(home / "knowledge.db")
    forget.forget(conn, ITEMS["person"])
    marks = [r[0] for r in conn.execute("SELECT mark FROM forgotten")]
    assert len(marks) > 8 and all(len(m) == 40 for m in marks) and not any(word in json.dumps([*r]).lower() for r in conn.execute("SELECT mark, kind, done, at FROM forgotten") for word in (PERSON, *re.findall("[a-z]*[g-z][a-z]*", PERSON)))  # `ada` alone may stand in a random mark
    conn.close()
    two = sqlite3.connect(":memory:")
    two.row_factory = sqlite3.Row
    migrations.migrate(two)
    assert forget._marks(two, [f"person {PERSON}"])[f"person {PERSON}"] not in marks


def test_words_that_others_use_stay_and_ordinary_ones_too(home):
    conn = connect(home / "knowledge.db")
    conn.execute("UPDATE lessons SET observation = 'The opening of a page about gaps was slow; prices, 2024 and Ben Sample are fine. See web:aaaa1111bbbb2222 at https://pages.example/essay and https://pages.example/essay/more'")
    forget.forget(conn, ITEMS["content"])
    assert conn.execute("SELECT observation FROM lessons").fetchone()[0] == "The … of a page about gaps was slow; …, 2024 and Ben Sample are fine. See … at … and https://pages.example/…/more"
    conn.close()


def test_columns_that_a_later_migration_adds_to_the_decisions_lose_the_words_too(home):
    conn = connect(home / "knowledge.db")
    conn.execute("ALTER TABLE person_decisions ADD COLUMN shown_json TEXT NOT NULL DEFAULT '[]'")
    conn.execute("ALTER TABLE person_decisions ADD COLUMN weight INTEGER")
    conn.execute("UPDATE content_segments SET text = text || ' quaglef' WHERE content_id = ?", (ITEMS["content"].id,))
    conn.execute("INSERT INTO persons (id, canonical_name) VALUES ('other-one', 'Other One')")
    rid = conn.execute("INSERT INTO person_reviews (kind, subject, source, said_json, candidates_json, why, points) VALUES ('mention', 'handle x other_one', NULL, '{\"platform\": \"x\", \"handle\": \"other_one\"}', '[]', NULL, 0)").lastrowid
    conn.execute("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by, shown_json, weight) VALUES (?, 'same', 'other-one', 'r', 'q', 'agent', '[\"quaglef\", \"kept\"]', 7)", (rid,))
    forget.forget(conn, ITEMS["content"])
    row = conn.execute("SELECT shown_json, weight FROM person_decisions WHERE review_id = ?", (rid,)).fetchone()
    assert "quaglef" not in row[0] and "kept" in json.loads(row[0]) and row[1] == 7
    conn.close()


def test_two_values_that_spell_a_word_by_chance_do_not_stop_it(home):
    """Values lie in the file without a gap. The first vocabulary has `slippage` as a term and as its label, and "slippageslippage" holds "pages"."""
    conn, db = connect(home / "knowledge.db"), home / "knowledge.db"
    conn.execute("INSERT INTO vocabulary (term, label, facet) VALUES ('zzqua', 'glefzz', 'concept')")
    conn.execute("UPDATE content_segments SET text = text || ' quaglef' WHERE content_id = ?", (ITEMS["content"].id,))
    forget.forget(conn, ITEMS["content"])
    assert forget.found_in(db, ["quaglef"]) and not forget._as_a_word(db, "quaglef")
    conn.execute("INSERT INTO vocabulary (term, label, facet) VALUES ('x1', 'one quaglef', 'concept')")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert forget._as_a_word(db, "quaglef")
    conn.close()


def test_nothing_to_forget_and_an_old_database(home):
    conn = connect(home / "knowledge.db")
    for wrong in ("content:web:none", "person:nobody"):
        with pytest.raises(CliError, match="not found"):
            forget.forget(conn, forget.item(wrong))
    for wrong in ("ada-example", "content:", "source:x:user:a"):
        with pytest.raises(CliError, match="say what to forget"):
            forget.item(wrong)
    conn.close()
    old = sqlite3.connect(":memory:", isolation_level=None)
    old.row_factory = sqlite3.Row
    old.execute("CREATE TABLE contents (id TEXT)")
    assert forget.allowed(old, [{"id": "a"}]) == [{"id": "a"}] and not forget.marked(old, ["content a"]), "a database without migration 012 refuses nothing and does not fail"
    with pytest.raises(CliError, match="012"):
        forget.look(old, ITEMS["content"])
