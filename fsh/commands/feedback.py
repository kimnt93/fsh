"""`fsh feedback add|list|handle`: user feedback. `fsh feedback <type> <id> <rating>` is in `fsh/core/user_cli.py`."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import runs
from fsh.core.output import Result


def add_(call: Call) -> Result:
    a = call.args
    return Result({"feedback_id": runs.add_feedback(call.conn(), a.target_type, a.target_id, a.rating, a.comment)})


def list_(call: Call) -> Result:
    return Result({"feedback": runs.list_feedback(call.conn(), call.args.status, call.args.limit)})


def handle(call: Call) -> Result:
    call.run_id()
    return Result(runs.handle_feedback(call.conn(), call.args.id))


def add(g: Leaves) -> None:
    p = g.leaf("add", add_)
    p.add_argument("--target-type", required=True, choices=runs.FEEDBACK_TARGETS)
    p.add_argument("--target-id", required=True)
    p.add_argument("--rating", required=True, type=int, choices=[-1, 0, 1])
    p.add_argument("--comment")
    p = g.leaf("list", list_)
    p.add_argument("--status", choices=["open", "handled"])
    p.add_argument("--limit", type=int, default=50)
    p = g.leaf("handle", handle)
    p.add_argument("id", type=int)
