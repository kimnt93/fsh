"""`fsh vocab …`: the controlled vocabulary."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import vocab
from fsh.core.output import Result


def lookup(call: Call) -> Result:
    return Result({"matches": vocab.lookup(call.conn(), call.args.phrase, call.args.limit)})


def add_(call: Call) -> Result:
    items, _ = call.json_items(call.args.file)
    return Result(vocab.add(call.conn(), items, call.run_id()))


def update(call: Call) -> Result:
    return Result(vocab.update(call.conn(), call.args.term, call.json(call.args.file), call.run_id()))


def merge(call: Call) -> Result:
    return Result(vocab.merge(call.conn(), call.args.src, call.args.dst, call.run_id()))


def list_(call: Call) -> Result:
    return Result({"terms": vocab.list_terms(call.conn(), call.args.facet)})


def export(call: Call) -> Result:
    return Result(vocab.export(call.conn(), call.path(call.args.out)))


def add(g: Leaves) -> None:
    p = g.leaf("lookup", lookup)
    p.add_argument("phrase")
    p.add_argument("--limit", type=int, default=5)
    p = g.leaf("add", add_)
    p.add_argument("--file", required=True)
    p = g.leaf("update", update)
    p.add_argument("term")
    p.add_argument("--file", required=True)
    p = g.leaf("merge", merge)
    p.add_argument("--from", dest="src", required=True)
    p.add_argument("--into", dest="dst", required=True)
    p = g.leaf("list", list_)
    p.add_argument("--facet")
    p = g.leaf("export", export)
    p.add_argument("--out", required=True)
