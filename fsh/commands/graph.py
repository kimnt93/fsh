"""`fsh graph` and `fsh timeline`: who says what, and how the support changed."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core.output import Result

NODE = "card:<number>, person:<id>, term:<key> or content:<id>"


def _graph(call: Call) -> Result:
    from fsh.core import graph as core
    a = call.args
    return Result(core.graph(call.conn(), a.node, a.depth, a.limit, core.period(a.first, a.last, call.ctx.now), call.ctx.now))


def _timeline(call: Call) -> Result:
    from fsh.core import graph as core
    return Result(core.timeline(call.conn(), call.args.node, call.ctx.now))


def graph(g: Leaves) -> None:
    p = g.single(_graph)
    p.add_argument("node", help=NODE)
    p.add_argument("--depth", type=int, choices=[1, 2], default=1, help="2: also the edges of its neighbours")
    p.add_argument("--limit", type=int, default=500, help="nodes, at most 500; the strongest stay, `total` counts all")
    p.add_argument("--from", dest="first", metavar="DAY", help="only what was said on this day (YYYY-MM-DD) or later")
    p.add_argument("--to", dest="last", metavar="DAY", help="only what was said on this day or earlier")


def timeline(g: Leaves) -> None:
    p = g.single(_timeline)
    p.add_argument("node", help=NODE)
