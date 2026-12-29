"""`fsh content …`: contents and their segments."""

from __future__ import annotations

from typing import Any

from fsh.commands._call import Call, Leaves
from fsh.core import content, outside
from fsh.core.output import Result


def add_(call: Call) -> Result:
    run_id = call.run_id()
    records, many = call.json_items(call.args.file)
    conn = call.conn_to_store()
    results: list[Any] = []
    warnings: list[str] = []
    try:
        for rec in records:
            r = content.add_content(conn, rec, run_id, by_hand=call.is_agent)
            warnings.extend(f"{r['id']}: {w}" for w in r.pop("warnings", []))
            results.append(r)
    finally:
        outside.match_later(conn, call.db, call.ctx.caller)
    return Result({"contents": results} if many else results[0], warnings)


def get(call: Call) -> Result:
    return Result(content.get_content(call.conn(), call.args.id, call.args.meta_only))


def view(call: Call) -> Result:
    a = call.args
    return Result(content.view_content(call.conn(), a.id, a.from_seq, a.to_seq))


def chunks(call: Call) -> Result:
    a = call.args
    return Result({"chunks": content.chunks(call.conn(), a.id, a.max_chars, a.overlap)})


def list_(call: Call) -> Result:
    a = call.args
    return Result({"contents": content.list_contents(call.conn(), a.status, a.platform, a.source, a.person, a.limit, a.provenance, a.search, a.type, a.medium)})


def claim(call: Call) -> Result:
    return Result(content.claim_content(call.conn(), call.args.id, call.run_id(), call.args.reprocess))


def done(call: Call) -> Result:
    a = call.args
    return Result(content.set_done(call.conn(), a.id, a.upto_seq, a.cards, a.transformer, call.run_id(), a.lease))


def fail(call: Call) -> Result:
    a = call.args
    return Result(content.set_failed(call.conn(), a.id, a.error, call.run_id(), a.lease))


def link_duplicate(call: Call) -> Result:
    return Result(content.link_duplicate(call.conn(), call.args.id, call.args.of, call.run_id()))


def search(call: Call) -> Result:
    a = call.args
    return Result({"hits": content.search_segments(call.conn(), a.text, a.platform, a.person, a.content, a.limit)})


def add(g: Leaves) -> None:
    p = g.leaf("add", add_)
    p.add_argument("--file", required=True, help="ContentRecord JSON (or array); '-' for stdin")
    p = g.leaf("get", get)
    p.add_argument("id")
    p.add_argument("--meta-only", action="store_true")
    p = g.leaf("view", view)
    p.add_argument("id")
    p.add_argument("--from-seq", type=int)
    p.add_argument("--to-seq", type=int)
    p = g.leaf("chunks", chunks)
    p.add_argument("id")
    p.add_argument("--max-chars", type=int, default=12000)
    p.add_argument("--overlap", type=int, default=2)
    p = g.leaf("list", list_)
    p.add_argument("--status")
    p.add_argument("--platform")
    p.add_argument("--source")
    p.add_argument("--person")
    p.add_argument("--type", help="content_type: video, short, stream, episode, article, page, post, paper, book, repo, file")
    p.add_argument("--medium", help="video, audio, article, social, paper, book, code, document, other (see `kb taxonomy`)")
    p.add_argument("--provenance", choices=["fetched", "missing", "metadata_only"], help="fetched: text fetched by a skill; missing: text without fetch_method (re-fetch); metadata_only: listed only")
    p.add_argument("--search", help="text in id, title or url")
    p.add_argument("--limit", type=int, default=50)
    p = g.leaf("claim", claim)
    p.add_argument("id")
    p.add_argument("--reprocess", action="store_true", help="mine an already processed content again")
    p = g.leaf("done", done)
    p.add_argument("id")
    p.add_argument("--upto-seq", type=int, required=True)
    p.add_argument("--cards", type=int, required=True)
    p.add_argument("--transformer")
    p.add_argument("--lease", type=int, help="the number that `content claim` answered with; without it the lease of your run counts")
    p = g.leaf("fail", fail)
    p.add_argument("id")
    p.add_argument("--error", required=True)
    p.add_argument("--lease", type=int, help="the number that `content claim` answered with; without it the lease of your run counts")
    p = g.leaf("link-duplicate", link_duplicate)
    p.add_argument("id")
    p.add_argument("--of", required=True)
    p = g.leaf("search", search)
    p.add_argument("text")
    p.add_argument("--platform")
    p.add_argument("--person")
    p.add_argument("--content")
    p.add_argument("--limit", type=int, default=20)
