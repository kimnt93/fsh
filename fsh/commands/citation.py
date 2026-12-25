"""`fsh citation …`: who said it."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import cards
from fsh.core.output import Result


def attribute(call: Call) -> Result:
    a = call.args
    return Result(cards.attribute_citation(call.conn(), a.id, a.person, a.role, a.confidence, call.run_id()))


def add(g: Leaves) -> None:
    p = g.leaf("attribute", attribute)
    p.add_argument("id", type=int)
    p.add_argument("--person", required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--confidence", type=float, required=True)
