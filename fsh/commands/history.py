"""`fsh history …`: which visited pages are worth reading."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import queue
from fsh.core.output import Result


def pending(call: Call) -> Result:
    return Result({"entries": queue.history_pending(call.conn(), call.args.limit)})


def mark(call: Call) -> Result:
    call.run_id()
    return Result(queue.history_mark(call.conn(), call.args.urls, call.args.triage))


def add(g: Leaves) -> None:
    p = g.leaf("pending", pending)
    p.add_argument("--limit", type=int, default=200)
    p = g.leaf("mark", mark)
    p.add_argument("urls", nargs="+")
    p.add_argument("--triage", required=True, choices=["queued", "not_relevant", "pending"])
