"""The leases of the queue and of the contents, on the real tables: QUE-R1 to QUE-R5 of `logic.json`. What decides without a database is tested in
`tests/unit/test_lease_decisions.py`. No test waits: a time is an argument."""

from __future__ import annotations

import ast
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from hypothesis import strategies as st

from fsh.core import budgets, cards, content, migrations, person_merge, queue, runs, translate, vocab
from fsh.core.db import connect
from fsh.core.output import CliError
from logic import leases_record, saved
from logic.every import every
from logic.leases_record import World
from tests.conftest import clean_env, make_card, make_decision, old_database

ROOT = Path(__file__).resolve().parents[2]
KINDS = pytest.mark.parametrize("kind", ["queue", "content"])
VIDEO = "youtube:abc123def45"


@pytest.fixture(scope="module")
def memory():
    db = leases_record.memory()
    yield db
    db.close()


@pytest.fixture(autouse=True)
def _no_budget_is_used_up(monkeypatch):
    monkeypatch.setattr(budgets, "exhausted", lambda conn, platform: False)


@pytest.fixture
def world(memory, kind) -> World:
    return World(memory, kind)


def wait(world: World, sec: int) -> None:
    world.now += timedelta(seconds=sec)


# --- any history ------------------------------------------------------------------------------------------

WORKER, ITEM = st.integers(1, 3), st.integers(1, 2)
TIMES = st.sampled_from([0, 1, 59, 60, 61, 1799, 1800, 1801, 3600]) | st.integers(0, 4000)
RESULT = st.sampled_from(["done", "failed", "skipped", "deferred", "pending"])
LEASE = st.none() | st.none() | st.integers(0, 6)
ASK = st.tuples(st.just("ask"), WORKER, ITEM)
END = st.tuples(st.just("end"), WORKER, ITEM, RESULT, LEASE, st.none() | st.sampled_from([1, 60, 3600]))
PASS = st.tuples(st.just("wait"), TIMES)
OVER = st.tuples(st.just("wait"), st.just(1800))
EVENT = st.one_of(ASK, ASK, ASK, END, END, PASS, OVER, OVER, st.tuples(st.just("write"), WORKER), st.tuples(st.just("crash"), WORKER),
                  st.tuples(st.just("hand"), ITEM, st.sampled_from(["waiting", "skipped"])))
HISTORY = st.lists(EVENT, max_size=30)
SHOWN = {"queue": {"pending": "waiting", "deferred": "waiting", "in_progress": "working", "done": "done", "failed": "failed", "skipped": "skipped"},
         "content": {"new": "waiting", "processing": "working", "processed": "done", "failed": "failed", "skipped_duplicate": "skipped"}}


class Ref:
    """One item as the rules describe it, in the seconds of a watch."""

    def __init__(self) -> None:
        self.state, self.number, self.count, self.run, self.ends, self.due, self.result = "waiting", 0, 0, 0, 0, 0, ""


def play_the_rules(world: World, history: list[tuple]) -> None:
    """Plays a history on the real code and on `Ref`; after each call both must say the same."""
    refs, t, given = {1: Ref(), 2: Ref()}, 0, {1: 0, 2: 0}
    is_queue = world.kind == "queue"
    for what, *about in history:
        before = world.rows()
        if what == "wait":
            t += about[0]
            wait(world, about[0])
        elif what == "crash":
            world.crash(about[0])
        elif what == "write":
            run = world.run(about[0])
            world.write(about[0])
            for r in refs.values():
                if r.state == "working" and r.run == run:
                    r.ends = t + 1800
        elif what == "ask":
            worker, item = about
            r, run = refs[item], world.run(worker)
            got = world.ask(worker, item)
            if not is_queue and r.state == "working" and t < r.ends and r.run == run:  # its own content: the same lease, renewed
                r.ends = t + 1800
                assert got and (got["lease"], got["lease_until"]) == (r.number, world_time(world, 1800))
            elif not (r.state == "waiting" and t >= r.due or r.state == "working" and t >= r.ends):
                assert got is None and world.rows() == before, "handed out while somebody has it, or before it is due"
            elif r.count == 5:
                assert got is None, "a sixth hand-out"
                r.result = "given up" if r.state == "working" else r.result
                r.state = "failed"
            else:
                r.state, r.number, r.count, r.run, r.ends, r.result = "working", r.number + 1, r.count + 1, run, t + 1800, ""
                assert got and (got["lease"], got["lease_until"]) == (r.number, world_time(world, 1800)), "not handed out"
                given[item] += 1
        elif what == "end":
            worker, item, result, lease, retry = about
            if not is_queue and (result in ("deferred", "pending") or result == "skipped" and lease is not None):
                continue  # there is no such call for a content
            r, run = refs[item], world.run(worker)
            got = world.end(worker, item, result, lease, retry)
            newest = r.number > 0 and r.run == run and lease in (None, r.number)
            if newest and r.state == "working":
                r.state = "waiting" if result in ("deferred", "pending") else result
                r.result, r.due = result, t + (retry or 0)
                assert got, "the newest lease was refused"
            elif newest and r.result == result:
                assert got and world.rows() == before, "the second call wrote something"
            elif lease is None and result in ("skipped", "pending") and not (r.state == "working" and t < r.ends):  # by hand
                assert got
                set_by_hand(r, "waiting" if result == "pending" else result, t + (retry or 0))
            else:
                assert got is None and world.rows() == before, "refused, and yet something changed"
        else:
            item, to = about
            r = refs[item]
            done = world.by_hand(item, to)
            if not is_queue and to == "waiting":
                if r.state == "done":  # new segments are new work
                    set_by_hand(r, "waiting", t)
            elif r.state == "working" and t < r.ends:
                assert not done and world.rows() == before
            else:
                assert done
                set_by_hand(r, to, t)
        for item, r in refs.items():
            row = world.lease(item)
            assert SHOWN[world.kind][world.status(item)] == r.state, (item, what)
            assert (row["number"], row["hand_outs"], row["result"] or "") == (r.number, r.count, as_stored(world, r.result)) if row else r.number == 0
            assert r.number == given[item]
            if r.state == "working":
                assert row["ends_at"] == world_time(world, r.ends - t) and row["run_id"] == r.run


def set_by_hand(r: Ref, to: str, due: int) -> None:
    r.result = "set by hand" if r.state == "working" else r.result
    r.count = 0 if to == "waiting" else r.count
    r.state, r.due = to, due


def as_stored(world: World, result: str) -> str:
    return "duplicate of web:other" if world.kind == "content" and result == "skipped" else result


def world_time(world: World, sec: int) -> str:
    return (world.now + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


@KINDS
def test_que_r1_r2_r3_r5_any_history(memory, kind):
    @every(st.tuples(HISTORY), at_once=1)
    def check(history):
        play_the_rules(World(memory, kind), history)
    check()


# --- a clock that is wrong --------------------------------------------------------------------------------

JUMP = st.sampled_from([1, 60, 1799, 1800, 86_400, 10 * 365 * 86_400]) | st.integers(1, 10**6)


@KINDS
def test_que_r1_a_clock_set_back_gives_nobody_a_second_lease(memory, kind):
    """`really` is a watch that nobody can set: for 30 minutes after a hand-out or a write nobody else gets the item."""
    @every(st.tuples(st.lists(st.one_of(ASK, ASK, PASS, OVER, st.tuples(st.just("write"), WORKER), st.tuples(st.just("back"), JUMP)), max_size=30)), at_once=1)
    def check(history):
        world, really, until, number = World(memory, kind), 0, {}, {1: 0, 2: 0}
        for what, *about in history:
            if what in ("wait", "back"):
                really += about[0] if what == "wait" else 0
                wait(world, about[0] if what == "wait" else -about[0])
            elif what == "write":
                run = world.run(about[0])
                world.write(about[0])
                until = {i: (r, really + 1800) if r == run and world.lease(i)["run_id"] == run and world.lease(i)["result"] is None else (r, e) for i, (r, e) in until.items()}
            elif got := world.ask(*about):
                worker, item = about
                run, end = until.get(item, (0, 0))
                assert really >= end or run == world.run(worker) and kind == "content", "two at once"
                assert got["lease"] == number[item] + 1 or got["lease"] == number[item] and run == world.run(worker)
                until[item], number[item] = (world.run(worker), really + 1800), got["lease"]
    check()


@KINDS
def test_que_r4_every_item_ends_whatever_happened_before(memory, kind):
    """Any history, with a clock that jumps both ways. Then workers go on asking, and each of them crashes: the item is done, failed or skipped soon."""
    @every(st.tuples(st.lists(st.one_of(EVENT, EVENT, EVENT, EVENT, st.tuples(st.just("back"), JUMP), st.tuples(st.just("ahead"), JUMP)), max_size=25), st.integers(0, 6)), at_once=1)
    def check(history, finishes_at):
        world = World(memory, kind)
        for what, *about in history:
            if what in ("wait", "back", "ahead"):
                wait(world, -about[0] if what == "back" else about[0])
            elif what == "end" and (kind == "queue" or about[2] not in ("deferred", "pending")):
                world.end(*about[:5])
            elif what in ("write", "crash"):
                getattr(world, what)(*about)
            elif what == "ask":
                world.ask(*about)
            elif what == "hand":
                world.by_hand(*about)
        for turn in range(2 + 5 + 1):  # at most an hour until a deferred item is due, then five leases, and the one who asks after them
            for item in (1, 2):
                if world.ask(1, item) and turn == finishes_at:
                    world.end(1, item, "done")
            world.crash(1)
            wait(world, 1800)
        assert {SHOWN[kind][world.status(i)] for i in (1, 2)} <= {"done", "failed", "skipped"}
    check()


# --- the borders, one test per rule and kind --------------------------------------------------------------

@KINDS
def test_que_r1_the_border(world):
    first = world.ask(1, 1)
    assert (world.at, first["lease"], first["lease_until"]) == ("2026-12-26T12:00:00Z", 1, "2026-12-26T12:30:00Z")
    wait(world, 1799)
    before = world.rows()
    assert world.ask(2, 1) is None and world.rows() == before
    wait(world, 1)
    second = world.ask(2, 1)
    assert (world.at, second["lease"], second["lease_until"]) == ("2026-12-26T12:30:00Z", 2, "2026-12-26T13:00:00Z")


def test_que_r1_an_item_that_was_put_off(memory):
    world = World(memory, "queue")
    world.ask(1, 1)
    assert world.end(1, 1, "deferred", None, 60) == {"id": 1, "status": "pending", "not_before": "2026-12-26T12:01:00Z"}
    wait(world, 59)
    assert world.ask(2, 1) is None
    wait(world, 1)
    assert world.ask(2, 1)["lease"] == 2
    assert world.end(2, 1, "deferred") == {"id": 1, "status": "deferred", "not_before": None}  # without a time it is due at once
    assert world.ask(1, 1)["lease"] == 3
    # put off for a minute by a clock that was a year ahead
    wait(world, 365 * 86_400)
    world.end(1, 1, "deferred", None, 60)
    wait(world, -365 * 86_400)
    assert world.ask(2, 1) is None
    wait(world, 60)
    assert world.ask(2, 1)["lease"] == 4


@KINDS
def test_que_r2_only_the_newest_lease_may_end_or_renew(world):
    world.ask(1, 1)
    wait(world, 1800)
    old = [("done", 1), ("failed", 1), ("done", None), ("failed", None)] + ([("deferred", 1), ("deferred", None), ("skipped", 1), ("pending", 1), ("skipped", None), ("pending", None)] if world.kind == "queue" else [("skipped", None)])
    world.ask(2, 1)
    for lease_2_is_over in (False, True):
        before = world.rows()
        for result, lease in old if not lease_2_is_over else [o for o in old if o != ("skipped", None) and o != ("pending", None)]:
            assert world.end(1, 1, result, lease, 60) is None and world.rows() == before, (result, lease)
        ends = world.lease(1)["ends_at"]
        world.write(1)
        assert world.lease(1)["ends_at"] == ends
        if not lease_2_is_over:
            assert world.end(2, 1, "done")
    # a run that never had it, and a number that was never given
    before = world.rows()
    assert world.end(3, 1, "done") is None and world.end(3, 1, "done", 2) is None and world.end(2, 1, "done", 3) is None and world.end(3, 2, "done", 0) is None and world.rows() == before


@KINDS
def test_que_r2_a_late_holder_may_still_finish_while_nobody_asked(world):
    world.ask(1, 1)
    world.ask(1, 2)
    wait(world, 90_000)
    world.write(1)
    assert world.ask(2, 1) is None  # renewed
    wait(world, 90_000)
    assert world.end(1, 1, "done") and world.end(1, 2, "failed", 1)
    assert (world.status(1), world.status(2)) == (("done", "failed") if world.kind == "queue" else ("processed", "failed"))


@KINDS
def test_que_r3_five_times_and_no_sixth(world):
    for n in range(1, 6):
        assert world.ask(1, 1)["lease"] == n
        world.crash(1)
        wait(world, 1799)
        assert world.ask(2, 1) is None
        wait(world, 1)
    assert world.ask(2, 1) is None and world.status(1) == "failed" and world.lease(1)["number"] == 5
    why = "handed out 5 times and never finished"
    if world.kind == "queue":
        assert [(i["id"], i["last_error"], i["lease_until"]) for i in queue.list_items(world.db, "failed")] == [(1, why, None)]
        assert world.by_hand(1, "waiting") and world.ask(2, 1)["lease"] == 6  # a person begins a new count; the numbers go on
        assert world.lease(1)["hand_outs"] == 1
    else:
        assert [(i["id"], i["lease_until"]) for i in content.list_contents(world.db, "failed")] == [("web:1", None)] and content.get_content(world.db, "web:1")["process_error"] == why
        assert world.ask(2, 1) is None and world.ask(2, 1, reprocess=True)["lease"] == 6
        assert world.lease(1)["hand_outs"] == 1


@KINDS
def test_que_r3_the_fifth_may_finish_until_somebody_asks(world):
    for asked in (False, True):
        item = 1 + asked
        for _ in range(5):
            world.ask(1, item)
            wait(world, 1800)
        if asked:
            world.ask(2, item)
        assert (world.end(1, item, "done", 5) is None) is asked


def test_que_r3_an_item_that_was_put_off_counts_on(memory):
    world = World(memory, "queue")
    for _ in range(5):
        assert world.ask(1, 1) and world.end(1, 1, "deferred", None, 1)
        wait(world, 1)
    assert world.ask(1, 1) is None and world.status(1) == "failed" and world.end(1, 1, "deferred", 5, 1)["status"] == "pending"  # its own answer, once more


@KINDS
def test_que_r3_new_work_begins_a_new_count(world):
    """A content that gets new segments, or an item that is set to `pending` by hand, many times."""
    for n in range(1, 9):
        assert world.ask(1, 1)["lease"] == n
        assert world.end(1, 1, "done") and world.by_hand(1, "waiting")


@KINDS
def test_que_r4_a_crash_of_each_worker_holds_nothing_up(world):
    for worker in (1, 2, 3):
        assert world.ask(worker, 1)
        world.crash(worker)
        wait(world, 1800)
    assert world.ask(1, 1)["lease"] == 4 and world.end(1, 1, "done")


@KINDS
def test_que_r4_a_lease_of_a_clock_that_was_far_ahead(world):
    wait(world, 10 * 365 * 86_400)
    world.ask(1, 1)
    wait(world, -10 * 365 * 86_400)
    assert world.ask(2, 1) is None and world.lease(1)["ends_at"] == "2026-12-26T12:30:00Z"
    wait(world, 1799)
    assert world.ask(2, 1) is None
    wait(world, 1)
    assert world.ask(2, 1)["lease"] == 2


@KINDS
def test_que_r5_the_same_answer_and_nothing_written(world):
    for item, result, other in ((1, "done", "failed"), (2, "failed", "done")):
        world.ask(1, item)
        first = world.end(1, item, result)
        wait(world, 5)
        before = world.rows()
        assert first and world.end(1, item, result) == first and world.end(1, item, result, 1) == first
        assert world.end(1, item, other) is None and world.end(1, item, other, 1) is None
        assert world.rows() == before
    # what happens to the item later changes no answer, as long as nobody gets a new lease
    first, before = world.end(1, 1, "done"), world.status(1)
    assert world.by_hand(1, "waiting") and world.status(1) != before
    assert world.end(1, 1, "done") == first
    world.ask(2, 1)
    assert world.end(1, 1, "done", 1) is None


def test_saved_leases_runs():
    expected, got = saved.runs("leases"), leases_record.record()
    assert sorted(got) == sorted(expected), saved.ADVICE
    for name, events in got.items():
        wrong = saved.difference(expected[name], events)
        assert not wrong, f"the run {name}, {wrong}. {saved.ADVICE}"


# --- the queue --------------------------------------------------------------------------------------------

@pytest.fixture
def three(conn, run_id):
    """Three items: 1 web, 2 web, 3 github."""
    for i, platform in enumerate(("web", "web", "github"), 1):
        queue.add(conn, {"target": f"t{i}", "target_kind": "query", "origin": "user", "platform": platform}, run_id)
    return conn


def refused(f, *args, **kw) -> CliError:
    with pytest.raises(CliError) as e:
        f(*args, **kw)
    return e.value


T0, T29, T30, T60 = (f"2026-12-26T{t}Z" for t in ("12:00:00", "12:29:59", "12:30:00", "13:00:00"))


def test_a_source_whose_day_is_used_up_is_not_handed_out_and_not_counted(three, run_id, monkeypatch):
    monkeypatch.setattr(budgets, "exhausted", lambda conn, platform: platform == "web")
    assert [i["id"] for i in queue.next_items(three, 5, None, run_id, T0)] == [3]
    assert {(r["status"], r["attempts"], r["lease"]) for r in queue.list_items(three) if r["platform"] == "web"} == {("pending", 0, None)}


def test_the_limit_counts_what_is_handed_out(three, run_id):
    assert queue.next_items(three, 0, None, run_id, T0) == []
    assert [i["id"] for i in queue.next_items(three, 2, None, run_id, T0)] == [1, 2]
    assert [i["id"] for i in queue.next_items(three, 2, None, run_id, T29)] == [3]
    assert [(i["id"], i["lease"], i["attempts"]) for i in queue.next_items(three, 5, None, run_id, T30)] == [(1, 2, 2), (2, 2, 2)]


def test_a_lease_without_a_run_is_held_by_its_number(three, run_id):
    (item,) = queue.next_items(three, 1, "github", None, T0)
    assert (item["lease"], item["lease_until"]) == (1, T30)
    e = refused(queue.update, three, 3, "done", run_id=run_id, now=T0)
    assert e.code == "CONFLICT" and "--lease" in e.message
    runs.renew(three, run_id, T29)
    assert queue.list_items(three, "in_progress")[0]["lease_until"] == T30
    assert queue.update(three, 3, "done", run_id=run_id, lease=1, now=T0)["status"] == "done"


# status -> what a call without a lease gets for an item that waits, that somebody else holds, whose lease has only run out, that is done
BY_HAND = {"done": "CCCC", "failed": "CCCC", "deferred": "CCCC", "skipped": "+C++", "pending": "+C++", "in_progress": "UUUU"}


@pytest.mark.parametrize("status", queue.STATUSES)
def test_what_a_stranger_may_set(three, run_id, status):
    got = ""
    for state in ("waits", "held", "run out", "done"):
        three.execute("DELETE FROM leases")
        three.execute("UPDATE explore_queue SET status = 'pending', not_before = NULL")
        if state != "waits":
            queue.next_items(three, 1, None, run_id, T0)
        if state == "done":
            queue.update(three, 1, "done", run_id=run_id, now=T0)
        stranger = runs.start_run(three, "stranger")
        try:
            queue.update(three, 1, status, "why", run_id=stranger, now=T30 if state == "run out" else T0)
            got += "+"
            assert queue.list_items(three, status)[0]["last_error"] == "why"
        except CliError as e:
            got += {"CONFLICT": "C", "USAGE": "U"}[e.code]
    assert got == BY_HAND[status]


def test_nobody_sets_in_progress_by_hand_and_the_holder_neither(three, run_id):
    queue.next_items(three, 1, None, run_id, T0)
    assert refused(queue.update, three, 1, "in_progress", run_id=run_id).code == "USAGE" == refused(queue.update, three, 1, "in_progress", run_id=run_id, lease=1).code


def test_an_item_that_somebody_holds_is_not_removed(three, run_id):
    queue.next_items(three, 1, None, run_id, T0)
    stranger = runs.start_run(three, "stranger")
    assert refused(queue.remove, three, 1, stranger, T29).code == "CONFLICT"
    assert queue.remove(three, 1, stranger, T30) == {"id": 1, "removed": 1} == queue.remove(three, 2, stranger, T0) | {"id": 1}
    assert three.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0 and refused(queue.remove, three, 1, stranger).code == "NOT_FOUND"


# --- the contents -----------------------------------------------------------------------------------------

def test_the_run_that_holds_a_content_may_claim_it_again(seeded, run_id):
    other = runs.start_run(seeded, "other")
    assert content.claim_content(seeded, VIDEO, run_id, now=T0) == {"id": VIDEO, "process_status": "processing", "processed_upto_seq": -1, "lease": 1, "lease_until": T30}
    again = content.claim_content(seeded, VIDEO, run_id, now=T29)
    assert (again["lease"], again["lease_until"]) == (1, "2026-12-26T12:59:59Z")
    e = refused(content.claim_content, seeded, VIDEO, other, now=T30)
    assert e.code == "CONFLICT" and f"run {run_id} until 2026-12-26T12:59:59Z" in e.message
    assert content.claim_content(seeded, VIDEO, run_id, now=T60)["lease"] == 2  # after the end it is a new one, and it counts


def test_a_checkpoint_renews_and_can_be_repeated(seeded, run_id):
    content.claim_content(seeded, VIDEO, run_id, now=T0)
    first = content.set_done(seeded, VIDEO, 0, 1, "kt-1.0", run_id, now=T29)
    assert first == {"id": VIDEO, "process_status": "processing", "processed_upto_seq": 0, "max_seq": 2, "cards_count": 1, "lease_until": "2026-12-26T12:59:59Z"}
    assert content.set_done(seeded, VIDEO, 0, 1, "kt-1.0", run_id, 1, T29) == first
    done = content.set_done(seeded, VIDEO, 2, 3, "kt-1.0", run_id, now=T30)
    assert done["process_status"] == "processed" and "lease_until" not in done
    assert content.set_done(seeded, VIDEO, 0, 1, "kt-1.0", run_id, now=T60) == done  # a checkpoint that comes after the end changes nothing
    content.add_content(seeded, {"id": VIDEO, "platform": "youtube", "content_type": "video", "segments": [{"seq": 0, "kind": "transcript", "locator": {"start_sec": 60}, "text": "one more"}]}, run_id)
    e = refused(content.set_done, seeded, VIDEO, 3, 4, None, run_id, now=T60)  # new segments need a new claim
    assert e.code == "CONFLICT" and "content claim" in e.hint
    assert content.claim_content(seeded, VIDEO, run_id, now=T60)["lease"] == 2


def test_only_the_holder_ends_a_content(seeded, run_id):
    other = runs.start_run(seeded, "other")
    for f, args in ((content.set_done, (VIDEO, 2, 0, None)), (content.set_failed, (VIDEO, "no"))):
        e = refused(f, seeded, *args, run_id, now=T0)
        assert e.code == "CONFLICT" and "content claim" in e.hint
    content.claim_content(seeded, VIDEO, run_id, now=T0)
    content.add_content(seeded, leases_record.record_of("x", 1), run_id)
    seeded.execute("UPDATE leases SET ends_at = ?", (T30,))
    for f, args in ((content.set_done, (VIDEO, 2, 0, None)), (content.set_failed, (VIDEO, "no")), (content.link_duplicate, (VIDEO, "web:x"))):
        assert refused(f, seeded, *args, other, now=T29).code == "CONFLICT"
    assert content.link_duplicate(seeded, VIDEO, "web:x", other, now=T30)["process_status"] == "skipped_duplicate"  # nobody holds it any more
    assert refused(content.set_done, seeded, VIDEO, 2, 0, None, run_id, now=T30).code == "CONFLICT"


def test_a_failed_content_comes_back_with_reprocess_only(seeded, run_id):
    content.claim_content(seeded, VIDEO, run_id, now=T0)
    content.set_done(seeded, VIDEO, 1, 1, None, run_id, now=T0)
    content.set_failed(seeded, VIDEO, "unreadable", run_id, now=T0)
    e = refused(content.claim_content, seeded, VIDEO, run_id, now=T0)
    assert e.code == "CONFLICT" and "unreadable" in e.message and "--reprocess" in e.hint
    assert content.claim_content(seeded, VIDEO, run_id, True, T0)["processed_upto_seq"] == -1


def test_segments_from_a_stranger_leave_the_lease_alone(seeded, run_id):
    other = runs.start_run(seeded, "other")
    content.claim_content(seeded, VIDEO, run_id, now=T0)
    more = {"id": VIDEO, "platform": "youtube", "content_type": "video", "segments": [{"seq": 0, "kind": "transcript", "locator": {"start_sec": 60}, "text": "one more"}]}
    assert content.add_content(seeded, more, other)["segments_added"] == 1
    assert content.add_content(seeded, {**more, "segments": []}, other)["process_status"] == "processing"
    assert [(c["process_status"], c["lease_until"]) for c in content.list_contents(seeded)] == [("processing", T30)]


# --- renewing ---------------------------------------------------------------------------------------------

def _writes(tmp: dict[str, Any]) -> dict[str, Any]:
    """Every write of segments, cards, citations and decisions, in an order in which each one can happen."""
    second = make_decision(make_card(claim="IF position below ma_10 at close THEN EXIT position", terms=["ma_10"], conditions=["close below the 10"], action="EXIT",
                                     citation={"content_id": VIDEO, "segment_seq": 1, "quote": "if it closes below the 10 I'm out", "speaker": {"person_id": None, "handle": "u/x", "role": "guest", "confidence": 0.5}}))
    return {
        "content add": lambda c, run: content.add_content(c, leases_record.record_of("new", 1), run),
        "content add, a known one": lambda c, run: content.add_content(c, leases_record.record_of("new", 1), run),
        "card commit": lambda c, run: cards.commit_decisions(c, [make_decision(), second], run),
        "card update": lambda c, run: cards.update_card(c, 1, {"notes_append": "more"}, "why", run),
        "card link": lambda c, run: cards.link_cards(c, 1, 2, "related", "why", run),
        "card unlink": lambda c, run: cards.unlink_cards(c, 1, 2, "related", "why", run),
        "citation attribute": lambda c, run: cards.attribute_citation(c, 2, "example-swing-trader", "owner", 0.9, run),
        "decision review": lambda c, run: cards.review_decision(c, 1, "agreed", None, run),
        "translate put": lambda c, run: translate.put(c, [{"content_id": VIDEO, "seq": 0, "source_lang": "vi", "text_en": "I sell a third."}], run),
        "vocab merge": lambda c, run: vocab.merge(c, "ma_10", "breakout", run),
        "person merge": lambda c, run: person_merge.merge(c, "example-swing-trader", "somebody-else", run, "owner"),
        "card merge": lambda c, run: cards.merge_cards(c, 2, 1, "why", run),
        "card undo": lambda c, run: cards.undo(c, c.execute("SELECT MAX(id) FROM card_history WHERE card_id = 2").fetchone()[0], run),
        "card retire": lambda c, run: cards.retire_card(c, 2, "why", run),
    }


def test_every_write_of_the_holder_renews_all_it_holds_and_no_other(seeded, run_id, monkeypatch):
    stranger = runs.start_run(seeded, "stranger")
    seeded.execute("INSERT INTO persons (id, canonical_name) VALUES ('somebody-else', 'Somebody Else')")
    queue.add(seeded, {"target": "t", "target_kind": "query", "origin": "user"}, run_id)
    queue.next_items(seeded, 1, None, run_id, T0)
    content.claim_content(seeded, VIDEO, run_id, now=T0)
    ends = lambda: {r[0] for r in seeded.execute("SELECT ends_at FROM leases")}
    assert ends() == {T30}
    for name, write in _writes({}).items():
        seeded.execute("UPDATE leases SET ends_at = ?", (T30,))
        monkeypatch.setattr(runs, "utc_now", lambda: T29)
        with monkeypatch.context() as m:  # a write that is rolled back renews nothing
            m.setattr(seeded_module(name), "transaction", _rolled_back)
            write(seeded, run_id)
            assert ends() == {T30}, name
            write(seeded, stranger)
        assert ends() == {T30}, name
        write(seeded, run_id)
        assert ends() == {"2026-12-26T12:59:59Z"}, name


def seeded_module(name: str) -> Any:
    return {"content": content, "translate": translate, "vocab": vocab, "person": person_merge}.get(name.split()[0], cards)


class _rolled_back:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, *_: object) -> None:
        self.conn.execute("ROLLBACK")


def test_what_writes_nothing_renews_nothing(seeded, run_id, monkeypatch):
    monkeypatch.setattr(runs, "utc_now", lambda: T29)
    content.claim_content(seeded, VIDEO, run_id, now=T0)
    ends = lambda: seeded.execute("SELECT ends_at FROM leases").fetchone()[0]
    bad = make_decision(make_card(terms=["no_such_term"]))
    assert cards.commit_decisions(seeded, [bad], run_id)[0]["status"] == "error" and ends() == T30
    assert [r["status"] for r in cards.commit_decisions(seeded, [bad, make_decision()], run_id)] == ["error", "committed"] and ends() != T30
    seeded.execute("UPDATE leases SET ends_at = ?", (T30,))
    assert cards.commit_decisions(seeded, [make_decision()], run_id)[0]["status"] == "already_committed" and ends() == T30
    content.set_done(seeded, VIDEO, 2, 1, None, run_id, now=T0)
    cards.update_card(seeded, 1, {"notes_append": "more"}, "why", run_id)  # a lease that is over stays over
    assert content.list_contents(seeded)[0]["lease_until"] is None and ends() == T0


# Every function that writes segments, cards, citations or decisions. A new one renews the lease of its run, or says here why not.
WRITERS = {
    ("cards", "_insert_card"): "in `commit_one`", ("cards", "_insert_citation"): "in `commit_one`", ("cards", "commit_one"): "in `commit_decisions`", ("cards", "_set_cols"): "in the functions that renew",
    ("cards", "_snapshot"): "the same", ("content", "_insert_segment"): "in `add_content`", ("content", "_update_content"): "in `add_content`",
    ("persons", "remove"): "no run: a person is deleted", ("persons", "_reject_appearance"): "in `decide`", ("persons", "cited"): "in `commit_one` and `attribute_citation`", ("eval_cli", "*"): "a database of its own", ("db", "*"): "the word index is built again",
    ("forget", "suspend"): "no run: only the user forgets", ("forget", "_quotes"): "the same", ("forget", "_texts"): "the same", ("forget", "_take_out"): "the same",
    ("contradictions", "align_links"): "in `commit_one`, `link_cards`, `merge_cards`, `undo` and `decide`",
}


def test_no_write_path_is_forgotten():
    writes = re.compile(r"(INSERT( OR \w+)? INTO|UPDATE|DELETE FROM) (content_segments|segment_translations|knowledge_cards|card_citations|card_links|card_history|dedup_decisions)\b")
    found = set()
    for file in sorted([*(ROOT / "fsh/core").glob("*.py"), *(ROOT / "fsh/commands").glob("*.py")]):
        for f in ast.parse(text := file.read_text(encoding="utf-8")).body:
            body = ast.get_source_segment(text, f) if isinstance(f, ast.FunctionDef) else ""
            if writes.search(body) and "renew(conn, run_id)" not in body and (file.stem, "*") not in WRITERS:
                found.add((file.stem, f.name))
    assert found == {w for w in WRITERS if w[1] != "*"}


def test_the_readers_with_ingest_renew(seeded, run_id, monkeypatch, capsys):
    from fsh.core import config, output
    from fsh.core.platform import PlatformAdapter, content_record, run_platform_cli

    class Adapter(PlatformAdapter):
        platform = "web"
        capabilities = frozenset({"fetch"})

        def fetch(self, item, **_):
            return content_record("web:read", "web", "article", [{"seq": 0, "kind": "paragraph", "locator": {"para": 1}, "text": "read"}], fetch_method="test")

    content.claim_content(seeded, VIDEO, run_id, now=T0)
    monkeypatch.setattr(runs, "utc_now", lambda: T29)
    try:
        run_platform_cli(Adapter(), argv=["fetch", "x", "--ingest", "--run", str(run_id), "--db", str(config.db_path())])
    except SystemExit as e:
        assert not e.code
    assert json.loads(capsys.readouterr().out)["data"]["ingest"]["status"] == "created"
    assert content.list_contents(seeded, "processing")[0]["lease_until"] == "2026-12-26T12:59:59Z"


# --- real processes ---------------------------------------------------------------------------------------

@pytest.fixture
def workers():
    """Starts workers in processes of their own, and ends those that are left."""
    started: list[subprocess.Popen] = []

    def start(db: Path, run: int, *more: str) -> subprocess.Popen:
        env = clean_env(PYTHONPATH=f"{os.environ['PYTHONPATH']}:{ROOT}", FSH_DB=str(db))
        started.append(subprocess.Popen([sys.executable, str(ROOT / "tests/integration/lease_worker.py"), str(run), *more], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env))
        return started[-1]

    yield start
    for p in started:
        p.kill()
        p.wait()
        p.stdin.close()
        p.stdout.close()


def said(p: subprocess.Popen) -> Any:
    line = p.stdout.readline()
    assert line, "the worker has ended"
    return json.loads(line)


@KINDS
def test_que_r1_two_processes_ask_at_once(conn, run_id, workers, kind):
    """Each takes one item after the other until none is left, of the contents the second one from the end: in every round each goes to one of them."""
    from fsh.core import config
    n, ids = 40, [f"web:{i}" for i in range(1, 41)]
    for i in range(1, n + 1):
        if kind == "queue":
            queue.add(conn, {"target": f"t{i}", "target_kind": "query", "origin": "user"}, run_id)
        else:
            content.add_content(conn, leases_record.record_of(str(i), 1), run_id)
    two = [workers(config.db_path(), runs.start_run(conn, f"worker {i}"), "next" if kind == "queue" else "claim") for i in (1, 2)]
    assert [said(p) for p in two] == ["ready", "ready"]
    both = 0
    for lease, now in enumerate((T0, T30, T60, "2026-12-26T13:30:00Z", "2026-12-26T14:00:00Z"), 1):
        for p, order in zip(two, (ids, ids[::-1])):
            p.stdin.write(" ".join([now, *(order if kind == "content" else [])]) + "\n")
            p.stdin.flush()
        a, b = (said(p) for p in two)
        assert sorted(a + b) == sorted([[i, lease] for i in (range(1, n + 1) if kind == "queue" else ids)]), lease
        both += bool(a) and bool(b)
    assert both, "one was always done before the other had begun"


def test_que_r1_two_commands_at_once(conn, run_id):
    from fsh.core import config
    fsh = str(Path(sys.executable).parent / "fsh")
    for i in range(12):
        queue.add(conn, {"target": f"t{i}", "target_kind": "query", "origin": "user"}, run_id)
    got = []
    for _ in range(3):
        two = [subprocess.Popen([fsh, "kb", "queue", "next", "--limit", "2", "--run", str(run_id)], stdout=subprocess.PIPE, text=True, env=clean_env(FSH_DB=str(config.db_path()))) for _ in range(2)]
        got += [i["id"] for p in two for i in json.loads(p.communicate(timeout=60)[0])["data"]["items"]]
    assert sorted(got) == list(range(1, 13))


def test_que_r4_a_worker_killed_between_hand_out_and_finish(seeded, run_id, workers):
    from fsh.core import config
    queue.add(seeded, {"target": "t", "target_kind": "query", "origin": "user"}, run_id)
    p = workers(config.db_path(), runs.start_run(seeded, "worker"), "take", T0)
    assert said(p) == [[1, 1], [VIDEO, 1]]
    p.kill()  # SIGKILL
    assert p.wait() == -9
    assert queue.next_items(seeded, 5, None, run_id, T29) == [] and refused(content.claim_content, seeded, VIDEO, run_id, now=T29).code == "CONFLICT"
    assert [i["lease"] for i in queue.next_items(seeded, 5, None, run_id, T30)] == [2] and content.claim_content(seeded, VIDEO, run_id, now=T30)["lease"] == 2
    assert queue.update(seeded, 1, "done", run_id=run_id, now=T30)["status"] == "done"


@pytest.mark.parametrize("what", ["commit", "done"])
def test_que_r4_a_worker_killed_in_the_middle_of_a_write(seeded, run_id, workers, what, tmp_path):
    from fsh.core import config
    (tmp_path / "d.json").write_text(json.dumps([make_decision()]), encoding="utf-8")
    p = workers(config.db_path(), runs.start_run(seeded, "worker"), what, T0, str(tmp_path / "d.json") if what == "commit" else "2")
    assert said(p) == "in the middle"
    p.kill()
    assert p.wait() == -9
    row = seeded.execute("SELECT * FROM leases").fetchone()
    assert (row["number"], row["ends_at"], row["result"]) == (1, T30, None)
    assert seeded.execute("SELECT (SELECT COUNT(*) FROM knowledge_cards) + (SELECT COUNT(*) FROM dedup_decisions)").fetchone()[0] == 0
    assert content.list_contents(seeded)[0]["process_status"] == "processing"
    assert refused(content.claim_content, seeded, VIDEO, run_id, now=T29).code == "CONFLICT"
    assert content.claim_content(seeded, VIDEO, run_id, now=T30)["lease"] == 2
    assert cards.commit_decisions(seeded, [make_decision()], run_id)[0]["status"] == "committed" and content.set_done(seeded, VIDEO, 2, 1, None, run_id)["process_status"] == "processed"


# --- a database of the old version ------------------------------------------------------------------------

@pytest.fixture
def old(tmp_path):
    """The database that the old code wrote, with work that its runs left behind."""
    c = connect(old_database(tmp_path / "home/knowledge.db"))
    c.execute("INSERT INTO explore_queue (id, target, target_kind, origin, status, attempts, last_error) VALUES (2, 'stuck', 'query', 'user', 'in_progress', 9, 'slow'), (3, 'over', 'query', 'user', 'done', 1, NULL), (4, 'later', 'query', 'user', 'deferred', 2, NULL)")
    for name, status, extra in (("claimed", "processing", {"_claim": {"run_id": 3, "at": "2026-12-25T11:27:19Z"}, "kept": 1}), ("bare", "processing", {}), ("over", "processed", {})):
        content.add_content(c, {**leases_record.record_of(name, 2), "extra": extra}, 3)
        c.execute("UPDATE contents SET process_status = ? WHERE id = ?", (status, f"web:{name}"))
    yield c
    c.close()


def test_migration_010_adds_one_table_and_changes_no_row(old):
    things = lambda: {r[0]: r[1] for r in old.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    rows = lambda: {t: [tuple(r) for r in old.execute(f"SELECT * FROM {t}")] for t in ("explore_queue", "contents", "content_segments", "agent_runs")}
    migrations.migrate(old, _without(10, old))
    before, kept = things(), rows()
    assert migrations.migrate(old)["applied"] == ["010_leases"]
    after = things()
    assert set(after) - set(before) == {"leases", "idx_leases_run"} and {k: after[k] for k in before} == before and rows() == kept
    assert old.execute("SELECT COUNT(*) FROM leases").fetchone()[0] == 0
    assert migrations.migrate(old)["applied"] == [] and rows() == kept


def _without(version: int, conn: sqlite3.Connection) -> Path:
    import shutil
    folder = Path(conn.execute("PRAGMA database_list").fetchone()["file"]).parent / "migrations"
    shutil.copytree(ROOT / "migrations", folder, ignore=shutil.ignore_patterns(f"{version:03d}*", "__pycache__"))
    return folder


def test_que_r1_work_that_the_old_version_left_behind_is_handed_out(old):
    migrations.migrate(old)
    me = runs.start_run(old, "me")
    assert refused(queue.update, old, 2, "done", run_id=3, now=T0).code == "CONFLICT"  # nobody holds it
    got = {i["id"]: (i["lease"], i["attempts"]) for i in queue.next_items(old, 5, None, me, T0)}
    assert got == {1: (1, 1), 2: (1, 10), 4: (1, 3)} and queue.list_items(old, "done")[0]["id"] == 3
    for name in ("claimed", "bare"):
        assert content.claim_content(old, f"web:{name}", me, now=T0)["lease"] == 1
    assert refused(content.claim_content, old, "web:over", me, now=T0).code == "CONFLICT"
    for n in range(2, 6):  # the nine old attempts do not count
        now = f"2026-12-26T{12 + n}:00:00Z"
        assert [i["lease"] for i in queue.next_items(old, 1, None, me, now) if i["id"] == 1] == [n] and content.claim_content(old, "web:bare", me, now=now)["lease"] == n
        assert 2 in [i["id"] for i in queue.next_items(old, 5, None, me, now)]
    assert queue.next_items(old, 5, None, me, T60.replace("26T13", "27T13")) == []
    assert "before that: slow" in {i["id"]: i for i in queue.list_items(old, "failed")}[2]["last_error"]


def test_no_output_shows_the_old_claim(old):
    for migrated in (False, True):
        if migrated:
            migrations.migrate(old)
        shown = json.dumps([content.get_content(old, "web:claimed"), content.list_contents(old), queue.list_items(old), content.view_content(old, "web:claimed")])
        assert "_claim" not in shown
        assert ("lease_until" in shown) is migrated
    content.claim_content(old, "web:claimed", 3, now=T0)
    assert old.execute("SELECT extra_json FROM contents WHERE id = 'web:claimed'").fetchone()[0] == '{"kept":1}'


def test_a_database_without_migration_010_hands_out_nothing_and_does_the_rest(old):
    migrations.migrate(old, _without(10, old))
    before = [tuple(r) for r in old.execute("SELECT * FROM explore_queue")]
    for f, args in ((queue.next_items, ()), (queue.update, (2, "pending")), (content.claim_content, ("web:bare", 3)), (content.set_done, ("web:bare", 1, 0, None, 3)), (content.set_failed, ("web:bare", "x", 3))):
        e = refused(f, old, *args)
        assert e.code == "CONFLICT" and "fsh kb migrate" in e.hint
    assert [tuple(r) for r in old.execute("SELECT * FROM explore_queue")] == before
    assert content.add_content(old, leases_record.record_of("over", 3), 3)["process_status"] == "new"
    assert content.link_duplicate(old, "web:bare", "web:over", 3)["process_status"] == "skipped_duplicate" and queue.remove(old, 3, 3)["removed"] == 1
    assert cards.update_card(old, 1, {"notes_append": "more"}, "why", 3)["id"] == 1


# --- the commands -----------------------------------------------------------------------------------------

def test_the_commands_name_the_lease(seeded, run_id, capsys):
    from tests.integration.test_kb_content import kb
    other, me = str(runs.start_run(seeded, "other")), str(run_id)
    for t in ("a", "b"):
        queue.add(seeded, {"target": t, "target_kind": "query", "origin": "user"}, run_id)
    (a, b) = (kb(capsys, "queue", "next", "--limit", "1", *more)[1]["data"]["items"][0] for more in (("--run", me), ()))
    assert (a["id"], a["lease"], b["id"], b["lease"]) == (1, 1, 2, 1) and a["lease_until"] == b["lease_until"] or a["lease_until"] < b["lease_until"]
    assert kb(capsys, "queue", "next", "--run", "999")[1]["error"]["code"] == "RUN_REQUIRED"
    code, env = kb(capsys, "queue", "update", "1", "--status", "done", "--run", other)
    assert (code, env["error"]["code"]) == (8, "CONFLICT") and a["lease_until"] in env["error"]["message"]
    assert kb(capsys, "queue", "update", "1", "--status", "done", "--run", me, "--lease", "2")[0] == 8
    first = kb(capsys, "queue", "update", "1", "--status", "done", "--run", me, "--lease", "1")
    assert first[0] == 0 and kb(capsys, "queue", "update", "1", "--status", "done", "--run", me)[1]["data"] == first[1]["data"]
    assert kb(capsys, "queue", "update", "2", "--status", "failed", "--error", "gone", "--run", me)[0] == 8
    assert kb(capsys, "queue", "update", "2", "--status", "failed", "--error", "gone", "--run", me, "--lease", "1")[0] == 0
    assert kb(capsys, "queue", "update", "2", "--status", "in_progress", "--run", me)[0] == 2

    code, env = kb(capsys, "content", "claim", VIDEO, "--run", me)
    assert code == 0 and env["data"]["lease"] == 1 and env["data"]["lease_until"].endswith("Z")
    code, held = kb(capsys, "content", "claim", VIDEO, "--run", other)
    assert code == 8 and env["data"]["lease_until"] in held["error"]["message"]
    assert kb(capsys, "content", "list", "--status", "processing")[1]["data"]["contents"][0]["lease_until"] == env["data"]["lease_until"]
    for argv in (("done", VIDEO, "--upto-seq", "2", "--cards", "0"), ("fail", VIDEO, "--error", "x")):
        assert kb(capsys, "content", *argv, "--run", other)[0] == 8 == kb(capsys, "content", *argv, "--run", me, "--lease", "7")[0]
    assert kb(capsys, "content", "link-duplicate", VIDEO, "--of", VIDEO, "--run", me)[0] == 6
    assert kb(capsys, "content", "fail", VIDEO, "--error", "x", "--run", me, "--lease", "1")[1]["data"]["process_status"] == "failed"


def test_next_takes_the_run_of_the_environment(seeded, run_id, capsys, monkeypatch):
    from tests.integration.test_kb_content import kb
    queue.add(seeded, {"target": "a", "target_kind": "query", "origin": "user"}, run_id)
    monkeypatch.setenv("FSH_RUN_ID", str(run_id))
    assert kb(capsys, "queue", "next")[1]["data"]["items"][0]["lease"] == 1
    assert seeded.execute("SELECT run_id FROM leases").fetchone()[0] == run_id
    assert kb(capsys, "queue", "update", "1", "--status", "done")[0] == 0
