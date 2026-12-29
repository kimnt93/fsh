"""`fsh search`: cards, content text, persons and rulebooks in one ranking."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import search as core
from fsh.core.output import Result


def answer(call: Call) -> Result:
    a = call.args
    filters = {"kind": a.kind.split(",") if a.kind else a.kind, "category": a.category.split(",") if a.category else a.category, "domain": a.domain, "horizon": a.horizon,
               "evidence_level_min": a.evidence_min, "person_id": a.person or None, "instruments": a.instrument or None, "min_persons": a.min_persons,
               "platform": a.platform or None, "content_type": a.content_type or None, "since": a.since, "language": a.language, "status": a.status}
    res = core.search(call.conn(), a.query, types=[t.strip() for t in a.types.split(",") if t.strip()], mode=a.mode, filters=filters, limit=a.limit, vectors=call.vectors, today=call.ctx.now)
    return Result({k: v for k, v in res.items() if k != "warnings"}, res["warnings"])


def search(g: Leaves) -> None:
    p = g.single(answer)
    p.add_argument("query", help="English text; say a question in another language in English first")
    p.add_argument("--types", default="cards,contents,persons,skills", help="data types to search: cards,contents,persons,skills")
    p.add_argument("--mode", default="auto", choices=["auto", "lexical", "semantic", "hybrid"])
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--kind", help="cards: rule,setup,observation,... (comma separated)")
    p.add_argument("--category", help="cards / skills: comma separated")
    p.add_argument("--domain")
    p.add_argument("--horizon")
    p.add_argument("--evidence-min", choices=["anecdotal", "claimed", "backtested", "audited"])
    p.add_argument("--person", action="append", help="person id (repeatable): cards, contents, skills")
    p.add_argument("--instrument", action="append")
    p.add_argument("--min-persons", type=int)
    p.add_argument("--platform", action="append", help="contents (repeatable)")
    p.add_argument("--content-type", action="append")
    p.add_argument("--since", help="contents: published on or after YYYY-MM-DD")
    p.add_argument("--language")
    p.add_argument("--status", help="contents: processed, new, ...")
