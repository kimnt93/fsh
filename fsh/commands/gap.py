"""`fsh gap …`: questions the knowledge base could not answer."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import queue
from fsh.core.output import Result


def add_(call: Call) -> Result:
    a, run = call.args, call.run_id()
    return Result(queue.gap_add(call.conn(), a.query, a.verdict, call.json(a.query_card) if a.query_card else None, run))


def list_(call: Call) -> Result:
    return Result({"gaps": queue.gap_list(call.conn(), call.args.status, call.args.limit)})


def update(call: Call) -> Result:
    call.run_id()
    a = call.args
    return Result(queue.gap_update(call.conn(), a.id, a.status, [int(x) for x in a.filled_by.split(",")] if a.filled_by else None))


def add(g: Leaves) -> None:
    p = g.leaf("add", add_)
    p.add_argument("--query", required=True)
    p.add_argument("--query-card")
    p.add_argument("--verdict", required=True, choices=queue.VERDICTS)
    p = g.leaf("list", list_)
    p.add_argument("--status", default="open", choices=[*queue.GAP_STATUSES, "any"])
    p.add_argument("--limit", type=int, default=100)
    p = g.leaf("update", update)
    p.add_argument("id", type=int)
    p.add_argument("--status", required=True, choices=queue.GAP_STATUSES)
    p.add_argument("--filled-by", help="comma-separated card ids")
