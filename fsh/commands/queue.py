"""`fsh queue …`: the exploration queue."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import queue
from fsh.core.output import Result


def add_(call: Call) -> Result:
    a, run = call.args, call.run_id()
    if a.file:
        items, _ = call.json_items(a.file)
    else:
        items = [{"target": a.target, "target_kind": a.target_kind, "platform": a.platform or "", "action": a.action, "origin": a.origin,
                  "origin_ref": a.origin_ref, "reason": a.reason, "priority": a.priority}]
    res = [queue.add(call.conn(), i, run) for i in items]
    return Result({"items": res} if a.file else res[0])


def next_(call: Call) -> Result:
    """A write: it hands the items out, to the run of the caller when it has one."""
    run = call.run_id() if call.given_run() is not None else None
    return Result({"items": queue.next_items(call.conn(), call.args.limit, call.args.platform, run)})


def update(call: Call) -> Result:
    a, run = call.args, call.run_id()
    return Result(queue.update(call.conn(), a.id, a.status, a.error, a.retry_after, run, a.lease))


def remove(call: Call) -> Result:
    return Result(queue.remove(call.conn(), call.args.id, call.run_id()))


def list_(call: Call) -> Result:
    return Result({"items": queue.list_items(call.conn(), call.args.status, call.args.limit)})


def add(g: Leaves) -> None:
    p = g.leaf("add", add_)
    p.add_argument("--target")
    p.add_argument("--target-kind", choices=queue.TARGET_KINDS)
    p.add_argument("--platform")
    p.add_argument("--action", default="fetch", choices=queue.ACTIONS)
    p.add_argument("--origin", choices=queue.ORIGINS)
    p.add_argument("--origin-ref")
    p.add_argument("--reason")
    p.add_argument("--priority", type=float, default=0.5)
    p.add_argument("--file")
    p = g.leaf("next", next_)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--platform")
    p = g.leaf("update", update)
    p.add_argument("id", type=int)
    p.add_argument("--status", required=True, choices=queue.STATUSES)
    p.add_argument("--error")
    p.add_argument("--retry-after", type=int)
    p.add_argument("--lease", type=int, help="the number that `queue next` answered with; without it the lease of your run counts")
    p = g.leaf("remove", remove, "delete a queue item (use update --status skipped to keep the history)")
    p.add_argument("id", type=int)
    p = g.leaf("list", list_)
    p.add_argument("--status", choices=queue.STATUSES)
    p.add_argument("--limit", type=int, default=100)
