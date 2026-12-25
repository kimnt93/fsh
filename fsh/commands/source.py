"""`fsh source …`: channels, feeds, sites."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import content
from fsh.core.db import transaction
from fsh.core.output import Result


def upsert(call: Call) -> Result:
    conn = call.conn()
    call.run_id()
    items, _ = call.json_items(call.args.file)
    with transaction(conn):
        results = [content.upsert_source(conn, src) for src in items]
    return Result({"sources": results})


def get(call: Call) -> Result:
    return Result(content.get_source(call.conn(), call.args.id))


def list_(call: Call) -> Result:
    a = call.args
    return Result({"sources": content.list_sources(call.conn(), a.platform, a.person, a.status, a.limit, a.no_person, a.search, a.kind, a.medium)})


def cursor(call: Call) -> Result:
    call.run_id()
    conn = call.conn()
    with transaction(conn):
        res = content.set_source_cursor(conn, call.args.id, call.args.set)
    return Result(res)


def add(g: Leaves) -> None:
    p = g.leaf("upsert", upsert)
    p.add_argument("--file", required=True)
    p = g.leaf("get", get)
    p.add_argument("id")
    p = g.leaf("list", list_)
    p.add_argument("--platform")
    p.add_argument("--person")
    p.add_argument("--status")
    p.add_argument("--no-person", action="store_true", help="sources nobody owns yet")
    p.add_argument("--kind", help="channel, feed, publication, user, author, group, site, book, paper, other")
    p.add_argument("--medium", help="video, audio, article, social, paper, book, code, document, other (what the source mostly publishes; see `kb taxonomy`)")
    p.add_argument("--search", help="text in id, title or url")
    p.add_argument("--limit", type=int, default=100)
    p = g.leaf("cursor", cursor)
    p.add_argument("id")
    p.add_argument("--set", required=True)
