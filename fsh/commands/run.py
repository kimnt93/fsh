"""`fsh run …`: agent runs."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves, parse_json
from fsh.core import runs
from fsh.core.output import Result


def start(call: Call) -> Result:
    a = call.args
    return Result({"run_id": runs.start_run(call.conn(), a.skill, a.goal, a.harness, a.model, a.parent)})


def end(call: Call) -> Result:
    a = call.args
    return Result(runs.end_run(call.conn(), call.run_id(), a.outcome, parse_json(a.stats, "--stats"), parse_json(a.errors, "--errors")))


def list_(call: Call) -> Result:
    a = call.args
    return Result({"runs": runs.list_runs(call.conn(), a.skill, a.since, a.limit)})


def add(g: Leaves) -> None:
    p = g.leaf("start", start)
    p.add_argument("--skill", required=True)
    p.add_argument("--goal")
    p.add_argument("--harness")
    p.add_argument("--model")
    p.add_argument("--parent", type=int)
    p = g.leaf("end", end)
    p.add_argument("--outcome", required=True, choices=runs.OUTCOMES)
    p.add_argument("--stats")
    p.add_argument("--errors")
    p = g.leaf("list", list_)
    p.add_argument("--skill")
    p.add_argument("--since")
    p.add_argument("--limit", type=int, default=20)
