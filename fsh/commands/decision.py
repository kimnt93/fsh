"""`fsh decision …`: the log of what was judged the same, a refinement or new."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import cards
from fsh.core.output import Result


def list_(call: Call) -> Result:
    a = call.args
    return Result({"decisions": cards.list_decisions(call.conn(), a.since, a.reviewed, a.limit)})


def review(call: Call) -> Result:
    call.run_id()
    a = call.args
    return Result(cards.review_decision(call.conn(), a.id, a.verdict, a.note))


def add(g: Leaves) -> None:
    p = g.leaf("list", list_)
    p.add_argument("--since")
    p.add_argument("--reviewed", choices=["none", "agreed", "overturned"])
    p.add_argument("--limit", type=int, default=50)
    p = g.leaf("review", review)
    p.add_argument("id", type=int)
    p.add_argument("--verdict", required=True, choices=["agreed", "overturned"])
    p.add_argument("--note")
