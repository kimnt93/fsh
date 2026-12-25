"""`fsh lesson …`: lessons learned."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import runs
from fsh.core.output import Result


def add_(call: Call) -> Result:
    a = call.args
    return Result({"lesson_id": runs.add_lesson(call.conn(), call.run_id(), a.skill, a.kind, a.observation, a.evidence, a.proposal)})


def list_(call: Call) -> Result:
    a = call.args
    return Result({"lessons": runs.list_lessons(call.conn(), a.status, a.skill, a.limit)})


def update(call: Call) -> Result:
    call.run_id()
    a = call.args
    return Result(runs.update_lesson(call.conn(), a.id, a.status, a.ref))


def add(g: Leaves) -> None:
    p = g.leaf("add", add_)
    p.add_argument("--skill", required=True)
    p.add_argument("--kind", required=True, choices=runs.LESSON_KINDS)
    p.add_argument("--observation", required=True)
    p.add_argument("--evidence")
    p.add_argument("--proposal")
    p = g.leaf("list", list_)
    p.add_argument("--status", choices=runs.LESSON_STATUSES)
    p.add_argument("--skill")
    p.add_argument("--limit", type=int, default=50)
    p = g.leaf("update", update)
    p.add_argument("id", type=int)
    p.add_argument("--status", choices=runs.LESSON_STATUSES)
    p.add_argument("--ref")
