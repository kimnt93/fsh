"""`fsh embed …`: the index for search by meaning."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import embed
from fsh.core.output import Result


def _kinds(call: Call) -> list[str]:
    return [k.strip() for k in call.args.kinds.split(",") if k.strip()]


def status(call: Call) -> Result:
    return Result(embed.status(call.conn()))


def sync(call: Call) -> Result:
    return Result(embed.sync(call.conn(), _kinds(call), call.args.limit))


def query(call: Call) -> Result:
    a = call.args
    return Result({"model": embed.model_id(), "hits": embed.vector_search(call.conn(), a.text, _kinds(call), a.limit)})


def add(g: Leaves) -> None:
    g.leaf("status", status)
    p = g.leaf("sync", sync, "embed every row without an up-to-date vector")
    p.add_argument("--kinds", default="card,person,skill", help="card,person,skill,segment")
    p.add_argument("--limit", type=int)
    p = g.leaf("query", query, "nearest rows to an English text")
    p.add_argument("--text", required=True)
    p.add_argument("--kinds", default="card")
    p.add_argument("--limit", type=int, default=10)
