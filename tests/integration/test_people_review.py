"""The review list around the rules of `test_people_rules.py`: a real terminal, two processes at once, the old database, what the readers state,
and the speed of the list. Every person and account here is invented."""

from __future__ import annotations

import fcntl
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest

from fsh.adapters import github, research
from fsh.core import cards, content, evidence, migrations, persons, runs
from fsh.core.db import connect
from fsh.core.output import CliError
from tests.conftest import clean_env, make_decision, old_database

ROOT = Path(__file__).resolve().parents[2]
VIDEO = "youtube:abc123def45"


# --- a terminal, and what is none ------------------------------------------------------------------------------------------------------

def own_terminal() -> None:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def review(home: Path, *argv: str, types: str = "", stdin: bool = True, stdout: bool = True, **env: str) -> dict:
    """`fsh review …` in a terminal, into which `types` goes when it asks. Without `stdin` or `stdout` that end is a pipe."""
    ours, theirs = pty.openpty()
    pipe = subprocess.PIPE
    p = subprocess.Popen([sys.executable, "-c", "from fsh.cli import main; main()", "review", *argv], stdin=theirs if stdin else pipe, stdout=theirs if stdout else pipe, stderr=subprocess.STDOUT if stdout else subprocess.DEVNULL,
                         env=clean_env(HOME=str(home), FSH_HOME=str(home), **{"PYTHONPATH": f"{clean_env()['PYTHONPATH']}:{ROOT}", **env}), start_new_session=True, preexec_fn=own_terminal if stdin else None)
    os.close(theirs)
    said, sent = b"", 0.0
    try:
        if not stdin:
            p.stdin.write(types.encode())
            p.stdin.close()
        until = time.monotonic() + 30
        source = ours if stdout else p.stdout.fileno()
        while time.monotonic() < until:
            if select.select([source], [], [], 0.1)[0]:
                try:
                    part = os.read(source, 65536)
                except OSError:
                    break
                if not part:
                    break
                said += part
            # Python's `input` misses a Ctrl-C that comes between its question and its first look at the keys, and hears the next one.
            if stdin and (b"to go on" in said or not stdout) and (not sent or types == "\x03" and time.monotonic() > sent + 0.5):
                os.write(ours, types.encode())
                sent = time.monotonic()
        p.wait(10)
    finally:
        if p.poll() is None:
            p.kill()
        os.close(ours)
        for s in (p.stdin, p.stdout):
            if s:
                s.close()
    text = said.decode().replace("\r\n", "\n")
    return json.loads(text[text.rindex('{"ok"'):])


@pytest.fixture
def home(tmp_path):
    """A home folder with a question, the answer "not the same" by an agent, and run 5 or later."""
    conn = connect(tmp_path / "knowledge.db")
    migrations.migrate(conn)
    run = runs.start_run(conn, "test", "g", "manual", "none")
    conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES (?, 'youtube', 'video', 'One', 'new')", (VIDEO,))
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example"}, run)
    asked = persons.match(conn, run, given=[{"content_id": VIDEO, "role": "guest", "name": "Ada Example"}])[0]
    persons.decide(conn, asked["review_id"], "not-same", "another employer", "Ada Example", person="ada-example", run_id=run)
    conn.close()
    return tmp_path, str(asked["review_id"]), str(run)


def test_ppl_r2_only_a_human_in_a_terminal_removes_it(home):
    folder, rid, run = home
    reopen = ("decide", rid, "--as", "reopen", "--reason", "I was wrong", "--run", run)
    ways = [dict(types=f"{rid}\n", stdin=False), dict(types=f"{rid}\n", stdout=False), dict(types=f"{rid}\n", stdin=False, stdout=False), dict(types="yes\n"), dict(types="\n"), dict(types=f"{rid}0\n"), dict(types="\x04"),
            dict(types="\x03")]
    for how in ways:
        got = review(folder, *reopen, FSH_YES="1", FSH_BY="owner", **how)
        assert got["ok"] is False and got["error"]["code"] == "USAGE", f"PPL-R2: {how} took it back: {got}"
    got = review(folder, *reopen, "--by", "agent", types=f"{rid}\n")
    assert got["ok"] is False, f"PPL-R2: an agent in a terminal is no human: {got}"
    conn = connect(folder / "knowledge.db")
    assert conn.execute("SELECT COUNT(*) FROM person_decisions WHERE removed_at IS NULL").fetchone()[0] == 1, "PPL-R2: it still holds"
    got = review(folder, *reopen[:-2], types=f"{rid}\n")  # the owner needs no run
    assert got["ok"] and (got["data"]["by"], got["data"]["status"]) == ("owner", "open"), f"PPL-R2: {got}"
    assert persons.match(conn, int(run), content_id=VIDEO)[0]["candidates"][0]["who"] == "ada-example", "PPL-R2: proposed again after that"
    conn.close()


def test_the_owner_decides_in_a_terminal_and_the_agent_anywhere(home):
    folder, rid, run = home
    same = ("decide", rid, "--as", "same", "--person", "ada-example", "--reason", "she told me")
    got = review(folder, *same, "--quote", "Ada", "--run", run, stdin=False, stdout=False)
    assert got["error"]["code"] == "CONFLICT"
    got = review(folder, *same, types=f"{rid}\n")
    assert got["ok"] and (got["data"]["by"], got["data"]["answer"], got["data"]["status"]) == ("owner", "same", "settled")
    conn = connect(folder / "knowledge.db")
    assert [tuple(r) for r in conn.execute("SELECT answer, by, removed_at IS NULL FROM person_decisions ORDER BY id")] == [("not_same", "agent", 0), ("same", "owner", 1)]
    assert conn.execute("SELECT person_id, proof FROM mentions").fetchone()[:] == ("ada-example", "decided by the owner: she told me")
    conn.close()


# --- two at once -----------------------------------------------------------------------------------------------------------------------

def side_by_side(db: Path, run: int, what: str, mine: tuple[str, str], lines: list[str]) -> list[tuple[dict, dict]]:
    """Both processes get each line at the same moment."""
    env = clean_env(PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{ROOT}")
    both = [subprocess.Popen([sys.executable, str(ROOT / "tests/integration/people_worker.py"), str(db), str(run), what, m], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1, env=env) for m in mine]
    try:
        assert [p.stdout.readline() for p in both] == ["ready\n"] * 2
        out = []
        for line in lines:
            for p in both:
                p.stdin.write(line + "\n")
                p.stdin.flush()
            out.append(tuple(json.loads(p.stdout.readline()) for p in both))
        return out
    finally:
        for p in both:
            p.stdin.close()
            p.wait(10)
            p.stdout.close()


def test_two_deciding_the_same_question_one_holds(home):
    folder, _, run = home
    conn = connect(folder / "knowledge.db")
    persons.upsert(conn, {"id": "ada-other", "canonical_name": "Ada Example", "affiliation": "Contoso Research"}, int(run))
    asked = []
    for i in range(20):
        content_id = f"podcast:show:{i}"
        conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES (?, 'podcast', 'episode', 'One', 'new')", (content_id,))
        asked.append(persons.match(conn, int(run), given=[{"content_id": content_id, "role": "guest", "name": "Ada Example"}])[0]["review_id"])
    got = side_by_side(folder / "knowledge.db", int(run), "decide", ("ada-example", "ada-other"), [str(i) for i in asked])
    for rid, pair in zip(asked, got):
        held = [g["person_id"] for g in pair if "refused" not in g]
        assert len(held) == 1 and [g.get("refused") for g in pair].count("CONFLICT") == 1, pair
        assert [r[0] for r in conn.execute("SELECT person_id FROM person_decisions WHERE review_id = ?", (rid,))] == held
    assert conn.execute("SELECT COUNT(*) FROM mentions WHERE status = 'linked'").fetchone()[0] == 20
    conn.close()


def test_ppl_r3_two_storing_the_same_new_name_get_two_records(home):
    folder, _, run = home
    names = [f"Lee Number{chr(97 + i)}" for i in range(15)]
    got = side_by_side(folder / "knowledge.db", int(run), "add", ("Fabrikam", "Contoso Research"), names)
    for name, pair in zip(names, got):
        first, second = sorted(pair, key=lambda g: len(g["id"]))
        assert second["id"] == f"{first['id']}-2" and [x["id"] for x in second["same_name"]] == [first["id"]] and "same_name" not in first, f"PPL-R3: {pair}"
    conn = connect(folder / "knowledge.db")
    assert conn.execute("SELECT COUNT(*) FROM persons WHERE id LIKE 'lee-%'").fetchone()[0] == 30, "PPL-R3: no record is lost"
    conn.close()


# --- the review list and its commands ----------------------------------------------------------------------------------------------------

def test_an_equal_answer_again_is_the_same_answer_and_a_later_one_never_reaches_a_person_who_is_gone(home):
    folder, rid, run = home
    conn = connect(folder / "knowledge.db")
    again = lambda: persons.decide(conn, int(rid), "not-same", "said again", "Ada", person="ada-example", run_id=int(run))
    assert again() == again() and conn.execute("SELECT COUNT(*) FROM person_decisions").fetchone()[0] == 1
    persons.upsert(conn, {"id": "ada-other", "canonical_name": "Ada Example", "affiliation": "Contoso Research"}, int(run))
    asked = persons.match(conn, int(run), content_id=VIDEO)[0]
    assert [c["who"] for c in asked["candidates"]] == ["ada-other"]
    persons.remove(conn, "ada-other", "made by mistake")
    with pytest.raises(CliError) as e:
        persons.decide(conn, asked["review_id"], "same", "the name", "Ada Example", person="ada-other", run_id=int(run))
    assert e.value.code == "CONFLICT" and conn.execute("SELECT COUNT(*) FROM mentions WHERE person_id IS NOT NULL").fetchone()[0] == 0
    persons.upsert(conn, {"id": "ada-third", "canonical_name": "Ada Example", "affiliation": "Fabrikam"}, int(run))
    persons.merge(conn, "ada-third", "ada-example", int(run))  # and one who was merged stands for the person they are now
    with pytest.raises(CliError) as e:
        persons.decide(conn, asked["review_id"], "same", "the name", "Ada Example", person="ada-third", run_id=int(run))
    assert e.value.code == "CONFLICT" and "ada-example" in e.value.message
    conn.close()


def test_a_decision_is_made_again_when_a_text_speaks_against_it(home):
    folder, _, run = home
    conn = connect(folder / "knowledge.db")
    persons.upsert(conn, {"id": "ben-sample", "canonical_name": "Ben Sample", "external_ids": {"orcid": "0099-0000-0000-0011"}}, int(run))
    persons.upsert(conn, {"id": "ben-other", "canonical_name": "Ben Sample", "affiliation": "Fabrikam"}, int(run))
    tell = lambda **m: persons.match(conn, int(run), given=[{"content_id": VIDEO, "role": "guest", "platform": "x", "handle": "ben_s", **m}])[0]
    first = tell(name="Ben Sample")
    persons.decide(conn, first["review_id"], "same", "their page", "Ben Sample", person="ben-other", run_id=int(run))
    assert tell()["person_id"] == "ben-other"
    conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES ('x:post:1', 'x', 'post', 'One', 'new')")
    later = persons.match(conn, int(run), given=[{"content_id": "x:post:1", "role": "account", "platform": "x", "handle": "ben_s", "name": "Ben Sample", "registry": {"orcid": "0099-0000-0000-0011"}}])[0]
    assert later["status"] == "review" and later["review_id"] == first["review_id"] and later["why"] == persons.NEWER
    done = persons.decide(conn, later["review_id"], "same", "the ORCID iD is theirs", "0099-0000-0000-0011", person="ben-sample", run_id=int(run))
    assert done["status"] == "settled" and {r[0] for r in conn.execute("SELECT person_id FROM mentions WHERE person_id IS NOT NULL")} == {"ben-sample"}
    assert conn.execute("SELECT COUNT(*) FROM person_appearances WHERE person_id = 'ben-other' AND match_status = 'confirmed'").fetchone()[0] == 0
    assert tell()["person_id"] == "ben-sample"
    conn.close()


def test_what_the_agent_cannot_settle_waits_for_the_owner(home):
    folder, _, run = home
    conn = connect(folder / "knowledge.db")
    asked = persons.match(conn, int(run), given=[{"content_id": VIDEO, "role": "author", "name": "Fabrikam Capital"}])[0]
    assert persons.decide(conn, asked["review_id"], "owner", "nothing says who it is", run_id=int(run))["status"] == "owner"
    assert [r["id"] for r in persons.review_list(conn, "owner")["reviews"]] == [asked["review_id"]] and persons.review_list(conn)["waiting"] == {"open": 0, "owner": 1}
    persons.match(conn, int(run), content_id=VIDEO)  # asked again, it still waits for the owner
    assert persons.review_list(conn)["waiting"] == {"open": 0, "owner": 1}
    assert persons.decide(conn, asked["review_id"], "no-person", "a fund", by="owner")["status"] == "settled"
    assert persons.match(conn, int(run), content_id=VIDEO)[1]["status"] == "no_person"
    conn.close()


def test_a_decision_needs_a_reason_and_a_quote_that_is_there(home):
    folder, _, run = home
    conn = connect(folder / "knowledge.db")
    conn.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'transcript', '{}', 'My guest today: Ben Sample of Fabrikam.')", (VIDEO,))
    persons.upsert(conn, {"id": "ben-sample", "canonical_name": "Ben Sample"}, int(run))
    rid = persons.match(conn, int(run), given=[{"content_id": VIDEO, "role": "guest", "name": "Ben Sample"}])[0]["review_id"]
    say = lambda reason, quote: persons.decide(conn, rid, "same", reason, quote, person="ben-sample", run_id=int(run))
    for reason, quote in (("", "Ben Sample"), ("  ", "Ben Sample"), ("the name", ""), ("the name", "Ben Sample of Contoso")):
        with pytest.raises(CliError) as e:
            say(reason, quote)
        assert e.value.code == "VALIDATION_ERROR"
    assert say("the host says so", "Ben Sample of Fabrikam")["status"] == "settled"
    conn.close()


def test_the_list_is_read_by_its_index_and_stays_quick(home):
    folder, _, _ = home
    conn = connect(folder / "knowledge.db")
    said, shown = json.dumps({"role": "guest", "name": "Ada Example"}), json.dumps([{"who": "ada-example", "points": 20}])
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO person_reviews (kind, subject, said_json, candidates_json, points) VALUES ('mention', ?, ?, ?, ?)", ((f"name {i}", said, shown, i % 90) for i in range(50_000)))
    conn.execute("COMMIT")
    plan = " ".join(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM person_reviews r WHERE r.status = 'open' ORDER BY r.points DESC, r.id LIMIT 20"))
    assert "idx_person_reviews_best" in plan and "TEMP B-TREE" not in plan
    took = []
    for _ in range(3):
        start = time.perf_counter()
        got = persons.review_list(conn)
        took.append(time.perf_counter() - start)
    assert [r["points"] for r in got["reviews"]] == [89] * 20 and got["waiting"]["open"] == 50_000 and min(took) < 1
    conn.close()


# --- the old database --------------------------------------------------------------------------------------------------------------------

OLD = ("persons", "person_aliases", "person_appearances", "person_links", "sources", "contents", "card_citations", "content_segments")


def test_migration_011_changes_no_old_row_and_puts_name_only_links_on_the_list(tmp_path):
    conn = connect(old_database(tmp_path / "knowledge.db"))
    folder = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", folder, ignore=shutil.ignore_patterns("011*", "__pycache__"))
    migrations.migrate(conn, folder)
    conn.execute("INSERT INTO sources (id, platform, kind) VALUES ('x:user:ada', 'x', 'user')")
    who = ("example-swing-trader",)
    rows = [("guest", "confirmed", "the same name"), ("host", "confirmed", "the bio on https://ada.example links here"), ("author", "needs_review", "perhaps"), ("mentioned", "confirmed", None), ("member", "rejected", "another person"),
            ("archive", "rejected", "same name [merged duplicate]")]
    conn.executemany("INSERT INTO person_appearances (person_id, content_id, role, match_confidence, match_status, evidence) VALUES (?, 'youtube:abc123def45', ?, 0.8, ?, ?)", [(*who, *r) for r in rows])
    conn.executemany("INSERT INTO person_links (person_id, url, kind, platform, handle, confidence, match_status, evidence) VALUES (?, ?, 'social', 'x', ?, 0.9, ?, ?)",
                     [(*who, "https://x.com/ada", "ada", "confirmed", "the name matches"), (*who, "https://x.com/ben", "ben", "confirmed", "their site links to it"), (*who, "https://x.com/cleo", "cleo", "rejected", "somebody else")])
    things = lambda: {r[0]: r[1] for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    kept = lambda: {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")] for t in OLD}
    before, rows_before = things(), kept()
    assert migrations.migrate(conn)["applied"] == ["011_who_is_meant"]
    after = things()
    new = {k: v for k, v in after.items() if k not in before}
    assert {k: after[k] for k in before} == before and kept() == rows_before
    assert all(k in {"mentions", "mention_keys", "page_accounts", "person_reviews", "person_review_keys", "person_decisions", "person_names", "name_words", "person_calls"} or k.startswith("idx_") for k in new)
    assert migrations.migrate(conn)["applied"] == [] and kept() == rows_before

    waiting = [(r["about"], (r.get("appearance") or r["link"])["evidence"]) for r in persons.review_list(conn, limit=100)["reviews"]]
    assert waiting == [("appearance", "the same name"), ("link", "the name matches"), ("appearance", "card citation"), ("appearance", "perhaps"), ("appearance", None)]
    assert [tuple(r) for r in conn.execute("SELECT kind, answer FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id ORDER BY r.id")] == [("appearance", "not_same"), ("link", "not_same")]
    # An old "no" holds like a new one, and an old link that waits proves nothing.
    conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES ('x:post:1', 'x', 'post', 'One', 'new')")
    tell = lambda handle: persons.match(conn, 3, given=[{"content_id": "x:post:1", "role": "account", "platform": "x", "handle": handle, "name": "Cleo Invented"}])[0]
    with pytest.raises(CliError) as e:
        persons.link_add(conn, {"person_id": who[0], "url": "https://x.com/cleo", "kind": "social", "evidence": "I think so", "quote": "cleo"}, 3)
    assert e.value.code == "CONFLICT"
    assert tell("cleo")["status"] != "linked" and tell("ada")["status"] != "linked" and tell("ben")["person_id"] == who[0]
    # The owner of the list settles an old one like any other.
    old = next(r for r in persons.review_list(conn, limit=100)["reviews"] if r["about"] == "link")
    persons.decide(conn, old["id"], "same", "their page names it", "https://x.com/ada", person=who[0], run_id=3)
    assert tell("ada")["person_id"] == who[0]
    conn.close()


def test_without_migration_011_reading_works_and_the_new_commands_say_what_to_do(tmp_path):
    conn = connect(old_database(tmp_path / "knowledge.db"))
    for call in (lambda: persons.review_list(conn), lambda: persons.match(conn, 3, content_id="youtube:abc123def45"), lambda: persons.upsert(conn, {"id": "ada", "canonical_name": "Ada"}, 3)):
        with pytest.raises(CliError) as e:
            call()
        assert e.value.code == "CONFLICT" and "fsh kb migrate" in e.value.hint
    assert persons.get(conn, "example-swing-trader")["aliases"] and persons.list_persons(conn)
    conn.close()


# --- cards, and what the readers state -----------------------------------------------------------------------------------------------------

def test_a_card_is_stored_although_nobody_knows_yet_who_speaks(seeded, run_id):
    assert cards.commit_decisions(seeded, [make_decision()], run_id)[0]["status"] == "committed"
    a = seeded.execute("SELECT match_status, evidence FROM person_appearances").fetchone()
    assert seeded.execute("SELECT person_id FROM card_citations").fetchone()[0] == "example-swing-trader" and a[:] == ("needs_review", "card citation")
    assert persons.review_list(seeded)["reviews"][0]["why"].startswith("proposed")


def test_add_content_keeps_the_stated_people_and_links_those_with_proof(conn, run_id):
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example", "external_ids": {"orcid": "0099-0000-0000-0011"}}, run_id)
    people = [evidence.mention(role="author", name="A. Example", registry={"orcid": "https://orcid.org/0099-0000-0000-0011"}), evidence.mention(role="author", name="Ada Example"), {"role": "author"}]
    record = {"id": "paper:openalex:W1", "platform": "paper", "content_type": "paper", "url": "https://openalex.org/W1", "title": "One", "segments": [{"seq": 0, "kind": "paragraph", "text": "Rates rise."}], "extra": {"people": people, "kept": 1},
              "source": {"id": "paper:site:openalex.org", "kind": "site"}, "fetch_method": "openalex", "mentions": ["@somebody"]}
    content.add_content(conn, json.loads(json.dumps(record)), run_id)
    assert json.loads(conn.execute("SELECT extra_json FROM contents WHERE id = 'paper:openalex:W1'").fetchone()[0]) == {"kept": 1}
    assert [tuple(r) for r in conn.execute("SELECT status, person_id FROM mentions ORDER BY id")] == [("linked", "ada-example"), ("review", None)]
    content.add_content(conn, json.loads(json.dumps(record)), run_id)
    assert conn.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 2 and len(persons.review_list(conn)["reviews"]) == 1
    assert json.loads(conn.execute("SELECT mentions_json FROM contents WHERE id = 'paper:openalex:W1'").fetchone()[0]) == ["@somebody"]


def test_what_openalex_and_github_state():
    work = {"authorships": [{"raw_author_name": "A. Example", "raw_orcid": None, "author": {"id": "https://openalex.org/A1", "display_name": "Ada Example", "orcid": "https://orcid.org/0099-0000-0000-0011"}, "institutions": [{"display_name": "Fabrikam"}, {}]}, {}],
            "topics": [{"display_name": "Credit Risk"}, {}]}
    assert research.people_of(work) == [{"role": "author", "name": "A. Example", "affiliation": "Fabrikam", "registry": {"orcid": "https://orcid.org/0099-0000-0000-0011", "openalex": "https://openalex.org/A1"}}, {"role": "author"}]
    assert research.topics_of(work) == ["Credit Risk"] and research.people_of({}) == research.topics_of({}) == []
    assert github.owner_of({"owner": {"login": "ada", "id": 7, "type": "User"}}) == {"people": [{"seq": 0, "role": "account", "platform": "github", "account_id": "7", "handle": "ada"}]}
    assert github.owner_of({"owner": {"login": "fabrikam", "id": 8, "type": "Organization"}}) == {}
