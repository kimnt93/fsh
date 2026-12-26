"""`fsh card …`: knowledge cards."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import cards
from fsh.core.output import CliError, Result


def validate(call: Call) -> Result:
    res = cards.validate_cards(call.conn(), call.json_items(call.args.file)[0], call.args.legacy)
    return Result({"valid": res["valid"], "errors": res["errors"]}, res["warnings"])


def candidates(call: Call) -> Result:
    a = call.args
    res, warns = cards.candidates(call.conn(), call.json_items(a.file)[0], a.index, a.limit, call.given_run(), call.vectors, call.ctx.now)
    return Result({"results": res}, warns)


def commit(call: Call) -> Result:
    run_id = call.run_id()
    results = cards.commit_decisions(call.conn(), call.json_items(call.args.file)[0], run_id, call.args.legacy)
    failed = [r for r in results if r["status"] == "error"]
    warnings = [f"decision {r['index']} failed: {r['error']['code']} {r['error']['message']}" for r in failed]
    return Result({"results": results, "committed": sum(r["status"] == "committed" for r in results), "errors": len(failed)}, warnings)


def search(call: Call) -> Result:
    a = call.args
    qc = call.json(a.query_card) if a.query_card else None
    res = cards.search_cards(call.conn(), qc, a.text, a.limit, a.mode, vectors=call.vectors, today=call.ctx.now)
    cards.attach_people(call.conn(), [r["card"] for r in res["results"] if isinstance(r.get("card"), dict)])
    return Result({"results": res["results"], "terms_used": res["terms_used"], "mode": res["mode"]}, res["warnings"])


def get(call: Call) -> Result:
    a = call.args
    return Result(cards.get_card(call.conn(), a.id, a.citations, a.links, a.history, a.why, a.as_of, call.ctx.now))


def quote(call: Call) -> Result:
    a = call.args
    if a.withdraw and a.restore or not any((a.withdraw, a.restore, a.evidence, a.stance)):
        raise CliError("USAGE", "say what changes: --withdraw or --restore, --evidence, --stance")
    return Result(cards.change_quote(call.conn(), a.id, a.reason, call.run_id(), a.restore if a.withdraw or a.restore else None, a.evidence, a.stance))


def update(call: Call) -> Result:
    return Result(cards.update_card(call.conn(), call.args.id, call.json(call.args.file), call.args.reason, call.run_id()))


def merge(call: Call) -> Result:
    a = call.args
    return Result(cards.merge_cards(call.conn(), a.src, a.dst, a.reason, call.run_id()))


def link(call: Call) -> Result:
    a = call.args
    return Result(cards.link_cards(call.conn(), a.src, a.dst, a.relation, a.reason, call.run_id()))


def unlink(call: Call) -> Result:
    a = call.args
    return Result(cards.unlink_cards(call.conn(), a.src, a.dst, a.relation, a.reason, call.run_id()))


def retire(call: Call) -> Result:
    return Result(cards.retire_card(call.conn(), call.args.id, call.args.reason, call.run_id()))


def undo(call: Call) -> Result:
    return Result(cards.undo(call.conn(), call.args.history_id, call.run_id()))


def list_(call: Call) -> Result:
    a = call.args
    return Result({"cards": cards.list_cards(call.conn(), a.person, a.category, None if a.status == "any" else a.status, a.since, a.limit, a.newest, a.kind, a.domain, a.evidence, a.horizon, a.action, call.ctx.now)})


def add(g: Leaves) -> None:
    p = g.leaf("validate", validate)
    p.add_argument("--file", required=True)
    p.add_argument("--legacy", action="store_true")
    p = g.leaf("candidates", candidates)
    p.add_argument("--file", required=True)
    p.add_argument("--index", type=int)
    p.add_argument("--limit", type=int, default=10)
    p = g.leaf("commit", commit)
    p.add_argument("--file", required=True, help="array of decision JSON (03 §3.3)")
    p.add_argument("--legacy", action="store_true", help="Phase 2 only: allow segment_seq null for contents without text")
    p = g.leaf("search", search)
    p.add_argument("--query-card")
    p.add_argument("--text")
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--mode", default="auto", choices=["auto", "lexical", "semantic", "hybrid"],
                   help="auto = hybrid (BM25 + vectors, RRF) when card embeddings exist, else lexical")
    p = g.leaf("get", get)
    p.add_argument("id", type=int)
    p.add_argument("--citations", action="store_true")
    p.add_argument("--links", action="store_true")
    p.add_argument("--history", action="store_true")
    p.add_argument("--why", action="store_true", help="the chain of each quote: words, place, link, day said, day read, person and proof, run, model, decision, and what it counts")
    p.add_argument("--as-of", metavar="DAY", help="the support on that day (2026-03-01, UTC). `support` says how well this store supports the claim, not whether it is true")
    p = g.leaf("list", list_)
    p.add_argument("--person")
    p.add_argument("--category")
    p.add_argument("--status", default="active", choices=["active", "merged", "retired", "any"])
    p.add_argument("--since")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--newest", action="store_true", help="newest cards first")
    for flag in ("kind", "domain", "evidence", "horizon", "action"):
        p.add_argument(f"--{flag}", help=f"only this {flag} (static list: kb taxonomy --entity cards)")
    p = g.leaf("update", update)
    p.add_argument("id", type=int)
    p.add_argument("--file", required=True)
    p.add_argument("--reason", required=True)
    p = g.leaf("merge", merge)
    p.add_argument("--from", dest="src", type=int, required=True)
    p.add_argument("--into", dest="dst", type=int, required=True)
    p.add_argument("--reason", required=True)
    for name, fn in (("link", link), ("unlink", unlink)):
        p = g.leaf(name, fn)
        p.add_argument("--from", dest="src", type=int, required=True)
        p.add_argument("--to", dest="dst", type=int, required=True)
        p.add_argument("--relation", default="related", choices=["related", "contradicts", "prerequisite", "example_of", "refines"])
        p.add_argument("--reason", required=True)
    p = g.leaf("retire", retire)
    p.add_argument("id", type=int)
    p.add_argument("--reason", required=True)
    p = g.leaf("quote", quote, "take a quote back or correct it, from today on; a card without a live quote is suspended")
    p.add_argument("id", type=int, help="the citation id (`card get <id> --why`)")
    p.add_argument("--withdraw", action="store_true", help="it is not in the source, or not about this")
    p.add_argument("--restore", action="store_true", help="it was right after all")
    p.add_argument("--evidence", choices=cards.EVIDENCE_ORDER, help="how well this quote is backed")
    p.add_argument("--stance", choices=cards.STANCES)
    p.add_argument("--reason", required=True)
    p = g.leaf("undo", undo)
    p.add_argument("--history-id", type=int, required=True)
