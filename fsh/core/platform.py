"""Platform adapter contract and the standard CLI (specs/05-platform-skills.md §1)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fsh.core import caller, config, content, forget, output, outside, persons, queue, runs, seen, shown, told
from fsh.core.db import OperationalError, has, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError, Result
from fsh.core.records import schema_errors
from fsh.core.segments import renumber

Opts = list[tuple[tuple[str, ...], dict[str, Any]]]


def item_ref(ref: str, id: str, kind: str, title: str | None = None, author_handle: str | None = None, published_at: str | None = None,
             snippet: str | None = None, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ref": ref, "id": id, "kind": kind, "title": title, "author_handle": author_handle, "published_at": published_at,
            "snippet": (snippet or "")[:300] or None, "metrics": metrics or {}, "known": False}


def profile_record(platform: str, source_id: str, handle: str, **kw: Any) -> dict[str, Any]:
    base = {"platform": platform, "source_id": source_id, "handle": handle, "display_name": None, "bio": None, "links": [], "followers": None,
            "verified": None, "avatar_url": None, "profile_url": None, "location": None, "joined_at": None, "known_person_id": None}
    base.update(kw)
    return base


def list_result(items: list[dict[str, Any]], next_cursor: str | None = None, source: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"items": items, "next_cursor": next_cursor, "source": source}


def content_record(id: str, platform: str, content_type: str, segments: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    """A ContentRecord dict with defaults; segments are renumbered from 0 and the record is schema-checked."""
    rec: dict[str, Any] = {"id": id, "platform": platform, "content_type": content_type, "segments": renumber(segments),
                           "fetched_at": utc_now(), "metrics": {}, "links": [], "mentions": [], "media": [], "extra": {}}
    rec.update({k: v for k, v in kw.items() if v is not None})
    errs = schema_errors("content_record", rec)
    if errs:
        raise CliError("INTERNAL", f"adapter produced an invalid ContentRecord: {errs[0]['path']} {errs[0]['problem']}", details=errs)
    return rec


def save_raw(platform: str, native_id: str, data: Any, ext: str = "json") -> str:
    """Save the original response under data/raw/<platform>/ so content can be re-parsed without re-fetching."""
    d = config.data_dir() / "raw" / platform
    d.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in native_id)[:120] or hashlib.sha1(native_id.encode()).hexdigest()[:12]
    p = d / f"{safe}.{ext}"
    p.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return config.stored_path(p)


def whole_text_hint(url: str, id: str) -> str:
    """The command that reads the whole paper `id` from its file, as a reader of a register names it in `extra.pdf_download_hint`. Address and id come from strangers."""
    return f"fsh read document fetch {shlex.quote(url)} --source-id {shlex.quote(id)}"


def whole_text_command(hint: str, id: str, run: int | None, who: str) -> str | None:
    """This command, complete, for whoever copies it into a shell (PAP-R3). `id`: as the store has it. None for an agent when the address does not stand its check (LCK-R1)."""
    url, sees = shlex.split(hint)[4], outside.sees(who)
    if not sees and not outside.address(url):
        return None
    return f"{whole_text_hint(url, id if sees else shown.neutral(id))} --ingest" + (f" --run {run}" if run is not None else "")


def since_ok(published_at: str | None, since: str | None) -> bool:
    """True when the item is not older than `since` (YYYY-MM-DD); items without a date are kept."""
    if not since or not published_at:
        return True
    return published_at[:10] >= since[:10]


class PlatformAdapter:
    """Base class; subclasses implement what the platform supports and list it in `capabilities`."""

    platform: str = ""
    capabilities: frozenset[str] = frozenset()
    #: extra argparse options per subcommand: {"search": [(("--type",), {"default": "video"}), ...]}
    opts: dict[str, Opts] = {}
    #: what only this reader can do: {name: (its options, handler)}. The handler gets the adapter, the arguments and a connection that sees everything
    verbs: dict[str, tuple[Opts, Callable[..., Any]]] = {}

    def search(self, query: str, *, limit: int = 20, since: str | None = None, **opts: Any) -> list[dict[str, Any]]:
        raise self._unsupported("search")

    def profile(self, target: str, **opts: Any) -> dict[str, Any]:
        raise self._unsupported("profile")

    def list(self, source: str, *, limit: int = 50, cursor: str | None = None, since: str | None = None, **opts: Any) -> dict[str, Any]:
        raise self._unsupported("list")

    def fetch(self, item: str, **opts: Any) -> dict[str, Any]:
        raise self._unsupported("fetch")

    def goes_on_at(self, source: str, **opts: Any) -> str | None:
        """For a reader that takes only what is new: the id of the source that `list` reads. With `--save-cursor` and without `--cursor` its `list` then gets
        `position`, what was stored for that source ("" at first), and answers with the next one. None: this reader has no position, only pages."""
        return None

    def _unsupported(self, what: str) -> CliError:
        return CliError("UNSUPPORTED", f"{self.platform} does not support '{what}'", f"supported: {', '.join(sorted(self.capabilities)) or 'none'}")


# --- standard CLI ---------------------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise CliError("USAGE", message)


def _add_opts(p: argparse.ArgumentParser, opts: Opts | None) -> None:
    for flags, kw in opts or []:
        p.add_argument(*flags, **kw)


def build_parser(adapter: PlatformAdapter, called: str | None = None) -> _Parser:
    root = _Parser(prog=f"fsh read {called or adapter.platform}")
    sub = root.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    common = _Parser(add_help=False)
    common.add_argument("--format", choices=["json", "text"], default="json")
    common.add_argument("--run", type=int)
    common.add_argument("--db")
    common.add_argument("--no-track", action="store_true", help="do not record the items in seen_items (specs/11 §1)")
    s = sub.add_parser("search", parents=[common])
    s.add_argument("query")
    s.add_argument("--new-only", action="store_true", help="drop items that were already fetched or skipped")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--since")
    _add_opts(s, adapter.opts.get("search"))
    p = sub.add_parser("profile", parents=[common])
    p.add_argument("target")
    p.add_argument("--ingest", action="store_true")
    _add_opts(p, adapter.opts.get("profile"))
    l = sub.add_parser("list", parents=[common])
    l.add_argument("source")
    l.add_argument("--limit", type=int, default=50)
    l.add_argument("--cursor")
    l.add_argument("--since")
    l.add_argument("--save-cursor", action="store_true")
    l.add_argument("--enqueue", action="store_true")
    l.add_argument("--catalog", action="store_true", help="store every unknown listed item as a metadata-only content (title, url, kind, duration, views) so the whole source is discovered")
    l.add_argument("--new-only", action="store_true", help="drop items that were already fetched or skipped")
    _add_opts(l, adapter.opts.get("list"))
    f = sub.add_parser("fetch", parents=[common])
    f.add_argument("item")
    f.add_argument("--ingest", action="store_true")
    f.add_argument("--full", action="store_true", help="print the whole ContentRecord instead of a summary")
    _add_opts(f, adapter.opts.get("fetch"))
    for name, (own, _handler) in adapter.verbs.items():
        _add_opts(sub.add_parser(name, parents=[common]), own)
    return root


def _opts(args: argparse.Namespace, skip: set[str]) -> dict[str, Any]:
    return {k: v for k, v in vars(args).items() if k not in skip}


STD_SKIP = {"cmd", "format", "run", "db", "ingest", "full", "save_cursor", "enqueue", "catalog", "new_only", "no_track", "query", "target", "source", "item", "limit", "since", "cursor"}


def _mark_known(conn: Any, items: list[dict[str, Any]]) -> None:
    if conn is None or not items:
        return
    ids = [i["id"] for i in items]
    known: set[str] = set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        try:
            known |= {r[0] for r in conn.execute(f"SELECT id FROM contents WHERE id IN ({','.join('?' * len(chunk))})", chunk)}
        except OperationalError:  # a database that was never migrated: nothing is known yet
            return
    for it in items:
        it["known"] = it["id"] in known


def _track(conn: Any, args: argparse.Namespace, platform: str, items: list[dict[str, Any]], source_id: str | None = None) -> None:
    """Record sightings when the call belongs to a run (`--run` or FSH_RUN_ID); an ad-hoc look-around leaves no trace."""
    if conn is None or getattr(args, "no_track", False) or not items:
        return
    try:
        run_id = runs.resolve_run(conn, args.run)
        seen.mark_seen(conn, platform, items, run_id, source_id)
    except (CliError, Exception):  # noqa: BLE001 - tracking must never break a fetch
        return


def _visit(conn: Any, args: argparse.Namespace, key: str, status: str, **kw: Any) -> None:
    if conn is None or getattr(args, "no_track", False):
        return
    try:
        seen.set_status(conn, key, status, runs.resolve_run(conn, args.run), **kw)
    except (CliError, Exception):  # noqa: BLE001
        return


def summarize(rec: dict[str, Any], record_path: str) -> dict[str, Any]:
    segs = rec["segments"]
    return {"id": rec["id"], "content_type": rec["content_type"], "title": rec.get("title"), "url": rec.get("url"), "segments": len(segs),
            "chars": sum(len(s["text"]) for s in segs), "published_at": rec.get("published_at"), "author": rec.get("author"),
            "preview": [s["text"][:160] for s in segs[:3]], "record_path": record_path}


def write_record(rec: dict[str, Any]) -> str:
    d = config.data_dir() / "records" / rec["platform"]
    d.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in rec["id"].split(":", 1)[1])[:120]
    p = d / f"{safe}.json"
    p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return config.shown_path(p)


def act(adapter: PlatformAdapter, args: argparse.Namespace, conn: Any, who: str) -> Result:
    """One call of a reader. `conn` sees every word; `who` asks."""
    skip = STD_SKIP
    if args.cmd in adapter.verbs:
        return Result(adapter.verbs[args.cmd][1](adapter, args, conn))
    if args.cmd == "search":
        items = _with_ids(conn, forget.allowed(conn, adapter.search(args.query, limit=args.limit, since=args.since, **_opts(args, skip))))
        _mark_known(conn, items)
        seen.annotate(conn, items)
        _track(conn, args, adapter.platform, items)
        total = len(items)
        if args.new_only:
            items = [i for i in items if not i["known"]]
        return Result({"items": items, "count": len(items), "hidden_known": total - len(items)})
    if args.cmd == "profile":
        prof = adapter.profile(args.target, **_opts(args, skip))
        data: dict[str, Any] = {"profile": prof}
        if conn is not None and has(conn, "persons"):
            data["person_candidates"], prof["known_person_id"] = _people(conn, args, adapter.platform, prof, who)
        if args.ingest:
            if conn is None:
                raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
            run_id = runs.resolve_run(conn, args.run)
            data["ingest"] = _ingest_source(conn, prof, run_id)
        return Result(data)
    if args.cmd == "list":
        forget.refuse_item(conn, args.source, adapter.platform)
        place = adapter.goes_on_at(args.source, **_opts(args, skip)) if args.save_cursor else None
        goes_on = place is not None and args.cursor is None
        res = adapter.list(args.source, limit=args.limit, cursor=args.cursor, since=args.since, **({"position": _position(conn, place)} if goes_on else {}), **_opts(args, skip))
        position = res.pop("position", None)
        res["items"] = _with_ids(conn, forget.allowed(conn, res["items"]))
        _mark_known(conn, res["items"])
        seen.annotate(conn, res["items"])
        _track(conn, args, adapter.platform, res["items"], (res.get("source") or {}).get("id"))
        data = dict(res)
        if args.new_only:
            data["items"] = [i for i in res["items"] if not i["known"]]
            data["hidden_known"] = len(res["items"]) - len(data["items"])
        if args.catalog:
            if conn is None:
                raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
            data["cataloged"] = _catalog_items(conn, adapter.platform, res, runs.resolve_run(conn, args.run))
            for it in res["items"]:
                if not it["known"] and it.get("visited") != "fetched":
                    _visit(conn, args, it["id"], "seen", platform=adapter.platform, url=it.get("ref"), title=it.get("title"))
        if args.enqueue or args.save_cursor:
            if conn is None:
                raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
            run_id = runs.resolve_run(conn, args.run)
            if args.enqueue:
                data["enqueued"] = [queue.add(conn, {"target": it["ref"], "target_kind": "url", "platform": adapter.platform, "action": "fetch",
                                                      "origin": "source_refresh", "origin_ref": (res.get("source") or {}).get("id") or args.source,
                                                      "reason": it.get("title") or "new item from source refresh", "priority": 0.4}, run_id)
                                    for it in res["items"] if not it["known"] and it.get("visited") != "queued"]
                for it in res["items"]:
                    if not it["known"] and it.get("visited") != "queued":
                        _visit(conn, args, it["id"], "queued", platform=adapter.platform, url=it.get("ref"), title=it.get("title"))
            if place is not None and not (goes_on and position is not None and (args.enqueue or args.catalog and not data["cataloged"]["failed"])):
                # The position passes only what was stored or queued, and paging by hand does not move it (SRC-R8).
                return Result(data, ["position_kept: the position of this source stays where it was. It moves on when a list that began there, without --cursor, queues or stores its entries (--enqueue, --catalog)"])
            if args.save_cursor and (res.get("source") or {}).get("id"):
                from fsh.core.db import transaction
                with transaction(conn):
                    content.upsert_source(conn, {"id": res["source"]["id"], "title": _new_source_title(conn, res["source"])})
                    content.set_source_cursor(conn, res["source"]["id"], position if goes_on else res.get("next_cursor"))
        return Result(data)
    forget.refuse_item(conn, args.item, adapter.platform)
    if args.full and not outside.sees(who):
        raise outside.error("the whole answer is not for an agent outside a session", "--ingest stores the text, and `fsh agent cards <content id>` makes cards of it")
    rec = adapter.fetch(args.item, **_opts(args, skip))
    forget.refuse_record(conn, rec)
    rec["id"] = shown.stored(conn, rec["id"]) if conn is not None else shown.neutral(rec["id"])
    hint, more, warnings = rec["extra"].pop("pdf_download_hint", None), {}, []
    if hint and (command := whole_text_command(hint, rec["id"], args.run, who)):
        more["read_whole_text"] = command
    elif hint:
        warnings = ["the address of the whole paper does not stand the check of fsh, so it is not shown: the user sees the command when they give this one themselves"]
    path = write_record(rec)
    _visit(conn, args, rec["id"], "fetched" if args.ingest else "seen", platform=adapter.platform, url=rec.get("url"), title=rec.get("title"))
    out = rec if args.full else summarize(rec, path)
    data = {"content": out, **more}
    if args.ingest:
        if conn is None:
            raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
        run_id = runs.resolve_run(conn, args.run)
        ing = content.add_content(conn, rec, run_id)
        data["ingest"] = ing
        if ing["status"] == "updated" and not args.full:  # as the store has it now: a better title may have been there
            now = conn.execute("SELECT title, url, published_at, content_type, author_handle FROM contents WHERE id = ?", (ing["id"],)).fetchone()
            out |= {k: now[k] for k in ("title", "url", "published_at", "content_type")} | {"author": {**(rec.get("author") or {}), "handle": now["author_handle"]}}
        return Result(data, warnings + ing.pop("warnings", []))
    return Result(data, warnings)


def _with_ids(conn: Any, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each id as the store has it: one that would be an order to a machine has another form there (`fsh/core/shown.py`)."""
    for it in items:
        it["id"] = shown.stored(conn, it["id"]) if conn is not None else shown.neutral(it["id"])
    return items


def run_platform_cli(adapter: PlatformAdapter, argv: list[str] | None = None, called: str | None = None) -> None:
    """Builds argparse with the standard subcommands, marks `known`, emits the envelope. It stores with a connection that sees every word, and an agent
    outside a session hears of the answer of the source only what `told` lets through (LCK-R1)."""
    output.begin()
    who = caller.caller()
    sees = outside.sees(who)
    output.setup_logging(config.log_level() if sees else "ERROR")  # at INFO the libraries write down what a site answers
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser(adapter, called)
    fmt = "text" if "--format" in argv and argv[argv.index("--format") + 1:][:1] == ["text"] else "json"
    try:
        args = parser.parse_args(argv)
    except CliError as e:
        output.fail(f"{adapter.platform}", e.code, e.message, e.hint, fmt=fmt)
        return
    command = f"{adapter.platform}.{args.cmd}"

    def run() -> Result:
        conn = None
        try:
            conn = outside.opened_to_store(config.db_path(args.db), who) if (args.db or config.db_path().exists()) else None
        except CliError:  # a setting that names no database, or one of another program
            raise
        except Exception:  # noqa: BLE001
            conn = None
        try:
            return act(adapter, args, conn, who)
        finally:
            if conn is not None:
                try:
                    outside.match_later(conn, config.db_path(args.db), who)
                finally:
                    conn.close()

    output.run_command(command, run if sees else lambda: for_an_agent(run, " ".join(argv)), fmt)


def for_an_agent(run: Callable[[], Result], said: str) -> Result:
    """What an agent outside a session hears of it. `said`: its own call."""
    res = told.plainly(run, said)
    data = told.told(res.data) | {k: res.data[k] for k in ("person_candidates", "read_whole_text") if k in res.data}
    return Result(data, [told.known(w, "") for w in res.warnings], res.meta)


def _people(conn: Any, args: argparse.Namespace, platform: str, prof: dict[str, Any], who: str) -> tuple[list[dict[str, Any]], str | None]:
    """Who in the store could this be, and whose account it is, as whoever asks sees the people there."""
    view = conn if outside.sees(who) else outside.opened(config.db_path(args.db), who)
    try:
        cands = persons.candidates(view, name=prof.get("display_name"), handle=prof.get("handle"), platform=platform)
        known = persons.known_account(view, platform, prof)
        return shown.turned(cands, shown.hidden(view)), shown.turned(known, shown.hidden(view))
    finally:
        if view is not conn:
            view.close()


_CONTENT_TYPES = {"video", "short", "stream", "episode", "post", "thread", "chat_window", "article", "paper", "book", "filing", "page", "question", "repo", "file", "idea", "script"}


def _new_source_title(conn: Any, src: dict[str, Any]) -> str | None:
    """A listing only knows a slug-like title: use it for a source we have never seen, never over the title a `profile --ingest` stored."""
    if conn.execute("SELECT 1 FROM sources WHERE id = ?", (src["id"],)).fetchone():
        return None
    return src.get("title")


def _position(conn: Any, source_id: str) -> str:
    row = conn.execute("SELECT crawl_cursor FROM sources WHERE id = ?", (shown.stored(conn, source_id),)).fetchone() if conn is not None else None
    return row[0] or "" if row else ""


def _catalog_items(conn: Any, platform: str, res: dict[str, Any], run_id: int) -> dict[str, Any]:
    """`list --catalog`: every listed item that is not stored yet becomes a metadata-only content (no segments, status `metadata_only`)."""
    src = res.get("source") or {}
    source = None
    if src.get("id"):
        parts = src["id"].split(":")
        source = {"id": src["id"], "kind": parts[1] if len(parts) > 2 else "source", "title": _new_source_title(conn, src)}
    counts = {"created": 0, "existing": 0, "failed": 0}
    errors: list[str] = []
    for it in res["items"]:
        if it.get("known"):
            counts["existing"] += 1
            continue
        m = it.get("metrics") or {}
        try:
            rec = content_record(it["id"], platform, it["kind"] if it.get("kind") in _CONTENT_TYPES else "post", [], url=it.get("ref"), title=it.get("title"),
                                 published_at=it.get("published_at"), duration_sec=int(m["duration"]) if m.get("duration") else None,
                                 metrics={k: v for k, v in m.items() if k != "duration" and v is not None}, source=source, fetch_method="list-catalog")
            status = content.add_content(conn, rec, run_id).get("status")
            counts["created" if status == "created" else "existing"] += 1
        except CliError as e:
            counts["failed"] += 1
            errors.append(f"{it['id']}: {e.message}"[:200])
    return {**counts, "errors": errors[:5]}


def _ingest_source(conn: Any, prof: dict[str, Any], run_id: int) -> dict[str, Any]:
    from fsh.core.db import transaction
    with transaction(conn):
        res = content.upsert_source(conn, {"id": prof["source_id"], "title": prof.get("display_name") or prof.get("handle"), "url": prof.get("profile_url"),
                                           "requires_session": False, "avatar_url": prof.get("avatar_url")})
    if prof.get("avatar_url"):  # a picture is nice to have: a failed download is a warning, never a failed profile
        from fsh.core import media
        try:
            img = media.download_image(prof["avatar_url"], "sources")
            with transaction(conn):
                content.upsert_source(conn, {"id": prof["source_id"], "avatar_path": img["path"], "avatar_sha256": img["sha256"]})
            res["avatar"] = {"path": img["path"], "width": img["width"], "height": img["height"]}
        except CliError as e:
            res["avatar_error"] = {"code": e.code, "message": e.message}
    return res
