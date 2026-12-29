"""DRF-R3 on both databases: a source is paused after 20 texts in a row without a new card, and automatic reading passes it over until somebody resumes it."""

from __future__ import annotations

import pytest
from hypothesis import strategies as st

from fsh.core import drift, forget, queue
from fsh.core.output import CliError
from logic.every import every
from tests.integration.sample_world import OLD, V, samples

SOURCES = ("web:site:one", "web:site:two")
FROM = {"one": dict(source=SOURCES[0]), "two": dict(source=SOURCES[1]), "ana": dict(site="invented", author="@Ana"), "ben": dict(site="invented", author="ben"), "ana elsewhere": dict(site="another", author="ana"),
        "nobody": dict(site="invented", author=None)}
NAMES = {"one": SOURCES[0], "two": SOURCES[1], "ana": "invented/ana", "ben": "invented/ben", "ana elsewhere": "another/ana"}


def ready(w):
    for s in SOURCES:
        w.conn.execute("INSERT INTO sources (id, platform, kind, url, title) VALUES (?, 'web', 'site', ?, ?)", (s, f"https://{s[-3:]}.example/", s))


def read(w, of: str, brought: str | None = None, copy: bool = False) -> str | None:
    """One text of this source is worked through. `brought`: the decision about its card."""
    cid = w.text(**FROM[of], copy="web:text-1" if copy else None)
    if brought in drift.MADE:
        w.card(text=cid, decision=brought)
    elif brought:
        w.quote(w.known, OLD, text=cid, decision=brought)
    return drift.worked_through(w.conn, cid, w.run)


def paused(w) -> set[str]:
    return {p["source"] for p in drift.paused_sources(w.conn)}


EVENT = st.tuples(st.sampled_from([*FROM, "one", "ana"]), st.sampled_from([None] * 12 + ["new", "related", "contradicts", "same", "refines", "disputes"]), st.sampled_from([False] * 4 + [True]))
LOG = st.lists(st.one_of(st.tuples(EVENT, st.integers(1, 24)), st.tuples(st.just("resume"), st.sampled_from(sorted(NAMES)))), min_size=1, max_size=8)


@every(st.tuples(LOG), ([(("one", None, False), 20)],), ([(("one", None, False), 19), (("one", None, True), 5), (("two", None, False), 1), (("one", None, False), 1)],), ([(("ana", None, False), 20), (("ben", "same", False), 19)],),
       ([(("one", None, False), 19), (("one", "new", False), 1), (("one", None, False), 19)],), ([(("ana", None, False), 21), ("resume", "ana"), (("ana", None, False), 19)],), at_once=1, steps=10)
def test_drf_r3_any_reading_log(log):
    """Beside it a plain count for each source: copies, failures (which never come to their end) and texts of nobody do not count and do not reset."""
    with samples() as w:
        ready(w)
        w.text()
        w.known = w.card(OLD)
        run, stopped = dict.fromkeys(NAMES, 0), set()
        for what, n in log:
            if what == "resume":
                if n in stopped:
                    drift.resume(w.conn, NAMES[n], "agent", w.run)
                    stopped.remove(n)
                    run[n] = 0
                continue
            of, brought, copy = what
            for _ in range(n):
                got = read(w, of, brought, copy)
                now = None
                if of in NAMES and not copy:
                    run[of] = 0 if brought in drift.MADE else run[of] + 1
                    if run[of] >= 20 and of not in stopped:
                        stopped.add(of)
                        now = NAMES[of]
                assert got == now, "DRF-R3: at the 20th text and not before, and no copy counts"
                assert paused(w) == {NAMES[s] for s in stopped}, "DRF-R3: this source and no other"
        states = dict(w.conn.execute("SELECT id, status FROM sources").fetchall())
        assert {s for s, state in states.items() if state == "paused"} == {NAMES[s] for s in stopped if s in ("one", "two")}


def test_a_text_that_is_worked_through_again_counts_when_it_brings_something():
    with samples() as w:
        ready(w)
        cid = w.text(**FROM["one"])
        for _ in range(3):
            drift.worked_through(w.conn, cid, w.run)
        assert len(w.rows("worked_texts")) == 1
        later = w.conn.execute("INSERT INTO agent_runs (skill, goal) VALUES ('test', 'again') RETURNING id").fetchone()[0]
        w.card(text=cid, run=later)
        drift.worked_through(w.conn, cid, later)
        assert [r[5] for r in w.rows("worked_texts").values()] == [0, 1]


def test_a_forgotten_text_leaves_the_count(tmp_path):
    with samples(tmp_path / "knowledge.db") as w:
        ready(w)
        texts = [w.text(**FROM["ana"]) for _ in range(21)]
        for t in texts[:19]:
            assert drift.worked_through(w.conn, t, w.run) is None
        forget.forget(w.conn, forget.item(f"content:{texts[0]}"))
        assert drift.worked_through(w.conn, texts[19], w.run) is None and drift.worked_through(w.conn, texts[20], w.run) == "invented/ana"


def items(w) -> dict[str, int]:
    out = {}
    for name, more in (("a list of the source brought it", dict(target="https://pages.example/a", target_kind="url", origin_ref=SOURCES[0])), ("the source itself", dict(target=SOURCES[0], target_kind="source")),
                       ("its page", dict(target="https://one.example/", target_kind="url")), ("a post of the author", dict(target="https://invented.example/ana/status/1", target_kind="url", platform="invented")),
                       ("the author", dict(target="@Ana", target_kind="handle", platform="invented"))):
        out[name] = queue.add(w.conn, {"platform": "web", "origin": "source_refresh", "action": "fetch", **more}, w.run)["id"]
    return out


def test_the_queue_passes_a_paused_source_over_and_a_number_does_too():
    with samples() as w:
        ready(w)
        w.text()
        for of in ("one", "ana"):
            for _ in range(20):
                read(w, of)
        waits = items(w)
        free = [queue.add(w.conn, {"platform": p, "origin": "user", "target_kind": k, "target": t}, w.run)["id"]
                for p, k, t in (("web", "url", "https://two.example/"), ("invented", "url", "https://invented.example/ben/status/1"), ("another", "handle", "@ana"), ("web", "url", "https://pages.example/ana/status/1"))]
        assert sorted(i["id"] for i in queue.next_items(w.conn, 20, run_id=w.run)) == free, "DRF-R3: text 21 is read by itself"
        for number in waits.values():
            with pytest.raises(CliError) as e:
                drift.pass_over(w.conn, w.conn.execute("SELECT * FROM explore_queue WHERE id = ?", (number,)).fetchone())
            assert e.value.code == "CONFLICT" and "fsh improve resume" in str(e.value.hint)
        drift.resume(w.conn, SOURCES[0], "owner", w.run)
        drift.resume(w.conn, "invented/@Ana", "agent", w.run)
        assert sorted(i["id"] for i in queue.next_items(w.conn, 20, run_id=w.run)) == sorted([*waits.values()]) and paused(w) == set()
        assert {r[7] for r in w.rows("source_pauses").values()} == {"owner", "agent"}
        with pytest.raises(CliError) as e:
            drift.resume(w.conn, SOURCES[0], "owner", w.run)
        assert e.value.code == "NOT_FOUND"


def test_a_source_that_somebody_has_paused_by_hand_is_passed_over_and_resumed_too():
    with samples() as w:
        ready(w)
        w.conn.execute("UPDATE sources SET status = 'paused' WHERE id = ?", (SOURCES[1],))
        assert drift.Paused(w.conn).source(SOURCES[1]) and not drift.Paused(w.conn).source(SOURCES[0])
        drift.resume(w.conn, SOURCES[1], "agent", w.run)
        assert not drift.Paused(w.conn) and w.conn.execute("SELECT status FROM sources WHERE id = ?", (SOURCES[1],)).fetchone()[0] == "active"


def test_a_site_is_learned_once_a_day_from_the_start_of_the_try():
    with samples() as w:
        assert drift.may_learn(w.conn, "invented", w.run) and not drift.may_learn(w.conn, "invented", w.run) and drift.may_learn(w.conn, "another", w.run)
        w.wait(0.99)
        assert not drift.may_learn(w.conn, "invented", w.run)
        w.wait(0.02)
        assert drift.may_learn(w.conn, "invented", w.run)
