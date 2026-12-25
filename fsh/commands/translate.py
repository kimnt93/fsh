"""`fsh translate …`: English translations of segments, written by the agent."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import translate
from fsh.core.output import Result


def pending(call: Call) -> Result:
    items = translate.pending(call.conn(), content_id=call.args.content, limit=call.args.limit)
    return Result({"count": len(items), "items": items})


def detect_pending(call: Call) -> Result:
    items = translate.detect_pending(call.conn(), call.args.limit, call.args.by_source)
    return Result({"count": len(items), "items": items})


def set_language(call: Call) -> Result:
    run = call.run_id()
    items, _ = call.json_items(call.args.file)
    return Result(translate.set_language(call.conn(), items, run))


def put(call: Call) -> Result:
    run = call.run_id()
    items, _ = call.json_items(call.args.file)
    return Result(translate.put(call.conn(), items, run))


def get(call: Call) -> Result:
    return Result({"translations": translate.get(call.conn(), call.args.content, call.args.seq)})


def add(g: Leaves) -> None:
    p = g.leaf("pending", pending)
    p.add_argument("--content")
    p.add_argument("--limit", type=int, default=50)
    p = g.leaf("detect-pending", detect_pending, "contents (or, with --by-source, sources) whose language the agent has not set")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--by-source", action="store_true", help="one entry per source with a sample from several of its contents")
    p = g.leaf("set-language", set_language, "store the agent's language verdicts")
    p.add_argument("--file", required=True)
    p = g.leaf("put", put)
    p.add_argument("--file", required=True)
    p = g.leaf("get", get)
    p.add_argument("content")
    p.add_argument("--seq", type=int)
