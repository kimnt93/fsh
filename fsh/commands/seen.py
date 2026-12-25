"""`fsh seen …`: items the explorers have looked at."""

from __future__ import annotations

from fsh.commands._call import Call, Leaves
from fsh.core import seen
from fsh.core.output import Result


def check(call: Call) -> Result:
    conn, keys = call.conn(), call.args.keys
    got = seen.lookup(conn, keys)
    known = {r[0] for r in conn.execute(f"SELECT id FROM contents WHERE id IN ({','.join('?' * len(keys))})", keys)}
    return Result({"items": [{"key": k, "in_contents": k in known, **(got.get(k) or {"status": None})} for k in keys]})


def mark(call: Call) -> Result:
    a, run = call.args, call.run_id()
    return Result(seen.set_status(call.conn(), a.key, a.status, run, platform=a.platform, note=a.note, url=a.url, title=a.title))


def list_(call: Call) -> Result:
    a = call.args
    return Result({"items": seen.list_items(call.conn(), platform=a.platform, status=a.status, source=a.source, limit=a.limit)})


def stats(call: Call) -> Result:
    return Result(seen.stats(call.conn()))


def add(g: Leaves) -> None:
    p = g.leaf("check", check, "status of item keys (visited? stored?)")
    p.add_argument("keys", nargs="+")
    p = g.leaf("mark", mark, "record a decision about an item (skipped / failed / fetched ...)")
    p.add_argument("--key", required=True)
    p.add_argument("--status", required=True, choices=list(seen.STATUSES))
    p.add_argument("--platform")
    p.add_argument("--note")
    p.add_argument("--url")
    p.add_argument("--title")
    p = g.leaf("list", list_)
    p.add_argument("--platform")
    p.add_argument("--status", choices=list(seen.STATUSES))
    p.add_argument("--source")
    p.add_argument("--limit", type=int, default=100)
    g.leaf("stats", stats)
