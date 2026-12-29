"""`fsh read <source> search|profile|list|fetch <what> [--ingest]`: the readers of the open sources (`fsh/core/platform.py`), and `fsh read --item <number>` for
an item of the queue. Every request goes through `fsh/core/http.py` and its limits. A reader waits for its turn, so this group never answers in the helper
process."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any, Iterator, Mapping
from urllib.parse import urlsplit

from fsh.core import output, sources
from fsh.core.output import CliError, Result

if TYPE_CHECKING:
    from fsh.core.db import Connection
    from fsh.core.platform import PlatformAdapter

READERS = {  # source -> its reader; the names of `config/sources.yaml`, and the kinds of pages that belong to `page`
    "arxiv": ("papers", "Papers"), "huggingface": ("papers", "Papers"), "openalex": ("research", "Research"), "semanticscholar": ("research", "Research"),
    "crossref": ("books", "Books"), "openlibrary": ("books", "Books"), "wikidata": ("wikidata", "Wikidata"),
    "hackernews": ("hackernews", "HackerNews"), "bluesky": ("bluesky", "Bluesky"), "stackexchange": ("stackexchange", "StackExchange"), "github": ("github", "GitHub"),
    "podcast": ("podcast", "Podcast"), "page": ("web", "Web"), "feed": ("rss", "RSS"), "forum": ("forum", "Forum"), "document": ("document", "Document"),
}
OF_PLATFORM = {"web": "page", "rss": "feed", "paper": "openalex", "book": "openlibrary", "file": "document"}  # where a platform of the store has another name than its reader
VERBS = ("search", "profile", "list", "fetch")
HOW = "fsh read --item <number> [--ingest] [--run <id>]"


def reader(source: str) -> PlatformAdapter:
    from importlib import import_module
    module, name = READERS[source]
    return getattr(import_module(f"fsh.adapters.{module}"), name)()


def main(argv: list[str] | None = None) -> None:
    words = output.take_ui(list(sys.argv[1:] if argv is None else argv))
    usage = f"fsh read <source> {'|'.join(VERBS)} <what> [--ingest]; {HOW}; sources: {', '.join(READERS)}"
    if not words or words[0] in ("-h", "--help"):
        print(usage)
        sys.exit(0 if words else 2)
    if words[0].startswith("--item"):
        return _item(words)
    source, rest = words[0], words[1:]
    if source not in READERS:
        entry = sources.entries().get(source)
        own = entry is not None and entry.own
        output.begin()
        return output.fail("read", "USAGE", f"{source} is a site with a warning: no plain request goes there" if own else f"no open source is called `{source}`", f"`fsh agent read {source} \"<what>\"`, once the user has turned it on" if own else usage)
    from fsh.core.platform import run_platform_cli
    if source == "semanticscholar" and rest[:1] == ["search"] and not any(a.startswith("--provider") for a in rest):
        rest += ["--provider", "s2"]
    run_platform_cli(reader(source), rest, source)


# --- an item of the queue ---------------------------------------------------------------------------------

def reader_of(item: Mapping[str, Any]) -> str:
    """The open source that reads this item: by its platform, else by the host of its address."""
    name = OF_PLATFORM.get(item["platform"] or "", item["platform"] or "")
    if name not in READERS:
        host = urlsplit(item["target"]).hostname if item["target_kind"] == "url" else None
        entry = sources.entries().get(name) or (sources.owner(sources.host_name(host)) if host else None)
        if entry is None:
            raise CliError("UNSUPPORTED", f"no reader takes item {item['id']}: it is a {item['target_kind']} without a source", "`fsh read <source> search \"<words>\"` looks for it at a source of your choice")
        if entry.own:
            raise CliError("SITE_OFF", f"item {item['id']} belongs to {entry.name}, a site with a warning: no plain request goes there", f"`fsh agent read --item {item['id']}` reads it in a locked session, once the user has turned the site on")
        name = entry.name if entry.name in READERS else "page"
    return name


def _calls(conn: Connection, item: Mapping[str, Any]) -> Iterator[tuple[str, list[str]]]:
    """The reader and its words. An entry of a feed that holds only a summary there is read at its own address."""
    name, verb = reader_of(item), {"crawl_source": "list"}.get(item["action"], item["action"])
    more: list[str] = []
    if verb == "fetch" and name in ("feed", "podcast") and "#" not in item["target"] and (r := conn.execute("SELECT url FROM sources WHERE id = ?", (item["origin_ref"] or "",)).fetchone()) and r[0]:
        more = ["--feed", r[0]]
    yield name, [verb, *more, "--", item["target"]]
    if verb == "fetch" and name in ("feed", "podcast") and item["target_kind"] == "url":
        yield "page", [verb, "--", item["target"]]


def of_item(conn: Connection, number: int, run: int | None, ingest: bool, who: str) -> Result:
    """Reads what a queue item names. Its end is the business of the caller: `fsh queue update`, or the loop of `fsh agent run`."""
    from fsh.core import drift
    from fsh.core.platform import act, build_parser
    item = conn.execute("SELECT * FROM explore_queue WHERE id = ?", (number,)).fetchone()
    if item is None:
        raise CliError("NOT_FOUND", f"queue item {number} not found")
    drift.pass_over(conn, item)
    why: CliError | None = None
    for name, words in _calls(conn, item):
        adapter = reader(name)
        store = {"fetch": ["--ingest"], "profile": ["--ingest"], "list": ["--catalog", "--enqueue", "--save-cursor"]}.get(words[0], []) if ingest else []
        try:
            res = act(adapter, build_parser(adapter, name).parse_args([words[0], *store, *(["--run", str(run)] if run is not None else []), *words[1:]]), conn, who)
            return Result({"item": number, "read_with": name, **res.data}, res.warnings, res.meta)
        except CliError as e:
            if e.code != "UNSUPPORTED":
                raise
            why = e
    raise why or CliError("UNSUPPORTED", f"no reader takes item {number}")


def _item(words: list[str]) -> None:
    from fsh.commands._script import _Parser
    from fsh.core import caller, config, outside
    from fsh.core.platform import for_an_agent
    who = caller.caller()
    p = _Parser(prog="fsh read", usage=HOW)
    p.add_argument("--item", type=int, required=True)
    p.add_argument("--ingest", action="store_true")
    p.add_argument("--run", type=int)
    p.add_argument("--format", choices=["json", "text"], default="json")
    output.begin()
    output.setup_logging(config.log_level() if outside.sees(who) else "ERROR")
    try:
        args = p.parse_args(words)
    except CliError as e:
        return output.fail("read.item", e.code, e.message, HOW)

    def run() -> Result:
        if not config.db_path().exists():
            raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
        conn = outside.opened_to_store(config.db_path(), who)
        try:
            return of_item(conn, args.item, args.run, args.ingest, who)
        finally:
            try:
                outside.match_later(conn, config.db_path(), who)
            finally:
                conn.close()

    def quietly() -> Result:
        """An agent may not see the address of the item, and an error could repeat it."""
        try:
            res = for_an_agent(run, "")
            return Result(res.data | {"item": args.item}, res.warnings, res.meta)
        except CliError as e:
            own = f"item {args.item}" in e.message
            raise CliError(e.code, e.message if own else f"queue item {args.item} could not be read ({e.code})", e.hint if own else None, e.retry_after_sec) from None

    output.run_command("read.item", run if outside.sees(who) else quietly, args.format)
