"""`fsh rulebook …` (the old `fsh kb skill …`, whose name its answers and its help keep): what one person does, as rules."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import person_skills
from fsh.core.output import CliError, Result


def upsert(call: Call) -> Result:
    conn, run = call.conn(), call.run_id()
    items, many = call.json_items(call.args.file)
    res = [person_skills.upsert_skill(conn, s, run) for s in items]
    return Result({"skills": res} if many else res[0])


def get(call: Call) -> Result:
    a = call.args
    if a.render == "markdown":
        return Result({"person_id": a.person, "markdown": person_skills.render_markdown(call.conn(), a.person, a.skill_name, a.category)})
    rows = person_skills.get_skills(call.conn(), a.person, a.skill_name, a.category)
    if not rows:
        raise CliError("NOT_FOUND", f"no rulebook for {a.person}")
    return Result({"skills": rows})


def list_(call: Call) -> Result:
    return Result({"skills": person_skills.list_skills(call.conn(), call.args.person)})


def add(g: Leaves) -> None:
    p = g.leaf("upsert", upsert)
    p.add_argument("--file", required=True)
    p = g.leaf("get", get)
    p.add_argument("person")
    p.add_argument("--skill-name")
    p.add_argument("--category")
    p.add_argument("--render", choices=["markdown"])
    p = g.leaf("list", list_)
    p.add_argument("--person")
