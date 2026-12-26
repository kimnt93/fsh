"""What decides about a lease, without a database or a clock: QUE-R1 to QUE-R5 of `logic.json`. The queue and the contents both ask these functions
(`tests/integration/test_lease_rules.py`)."""

from __future__ import annotations

from datetime import datetime, timedelta

from hypothesis import strategies as st

from fsh.core import runs
from fsh.core.runs import Lease, ask, speak
from logic.every import every

NOW = datetime(2026, 12, 26, 12, 0, 0)
RESULTS = ("done", "failed", "skipped", "pending", "deferred")


def at(sec: int) -> str:
    return (NOW + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")


# Seconds from now to the end of the lease; the times lie around the borders.
LEFT = st.sampled_from([-1801, -1800, -1, 0, 1, 2, 1799, 1800, 1801, 86_400, 10**8]) | st.integers(-10**6, 10**6)
RUN = st.none() | st.integers(1, 3)
OPEN = st.builds(lambda n, h, r, left: (Lease(n, h, r, at(left)), left), st.integers(1, 9), st.integers(1, 7), RUN, LEFT)
OVER = st.builds(lambda n, h, r, result: (Lease(n, h, r, None, result, {"id": 1}), None), st.integers(1, 9), st.integers(0, 7), RUN, st.sampled_from([*RESULTS, "given up", "set by hand"]))
ANY = st.one_of(OPEN, OPEN, OVER, st.just((Lease(), None)))


@every(st.tuples(ANY, RUN))
def test_que_r1_handed_out_when_it_waits_or_its_lease_has_ended(drawn, run):
    lease, left = drawn
    said, new = ask(lease, run, at(0))
    assert (said == "held") is (left is not None and left > 0)
    if said == "handed":
        assert new == Lease(lease.number + 1, lease.hand_outs + 1, run, at(1800))


def test_que_r1_the_border():
    said, first = ask(Lease(), 7, "2026-12-26T12:00:00Z")
    assert (said, first) == ("handed", Lease(1, 1, 7, "2026-12-26T12:30:00Z"))
    assert ask(first, 8, "2026-12-26T12:29:59Z") == ("held", first)
    assert ask(first, 8, "2026-12-26T12:30:00Z") == ("handed", Lease(2, 2, 8, "2026-12-26T13:00:00Z"))


@every(st.tuples(ANY, RUN, st.none() | st.integers(0, 10), st.sampled_from(RESULTS)))
def test_que_r2_r5_only_the_newest_lease_speaks_and_only_once(drawn, run, number, result):
    """Every lease of the newest number, whoever asks and however late: `yes` while nothing has ended it, `again` for what has."""
    lease, left = drawn
    named = number is not None
    holder = lease.number > 0 and (number == lease.number and (lease.run is None or lease.run == run) if named else lease.run is not None and lease.run == run)
    want = "no" if not holder else "yes" if left is not None else "again" if lease.result == result else "no"
    assert speak(lease, run, number, result) == want


@every(st.tuples(ANY, RUN))
def test_que_r3_no_sixth_hand_out(drawn, run):
    lease, left = drawn
    said, new = ask(lease, run, at(0))
    if left is None or left <= 0:
        assert said == ("spent" if lease.hand_outs >= 5 else "handed")
    assert new.hand_outs <= max(5, lease.hand_outs)
    if said == "spent":
        assert (new.number, new.hand_outs, new.ends_at) == (lease.number, lease.hand_outs, None) and new.result
        assert speak(new, lease.run, lease.number, "done") == ("again" if lease.result == "done" else "no")


@every(st.tuples(ANY, RUN))
def test_que_r4_whoever_asks_waits_30_minutes_at_most(drawn, run):
    """Also for a lease that began under a clock that was years ahead."""
    lease, left = drawn
    said, new = ask(lease, run, at(0))
    if said == "held":
        assert new == lease._replace(ends_at=min(lease.ends_at, at(1800)))
        assert ask(new, run, at(1800))[0] in ("handed", "spent")


def test_a_time_is_one_text_with_whole_seconds():
    from fsh.core.ids import utc_now
    assert runs.later("2026-12-31T23:59:59Z", timedelta(seconds=1)) == "2027-01-01T00:00:00Z"
    assert runs.later(utc_now(), timedelta()) <= utc_now()
