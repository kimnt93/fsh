"""`fsh read <source> search|profile|list|fetch <what> [--ingest]`: the readers of the open sources, with the options and the answers they have as
scripts of the skills (`fsh/core/platform.py`). Every request goes through `fsh/core/http.py` and its limits. A reader waits for its turn, so this
group never answers in the helper process."""

from __future__ import annotations

import sys

from fsh.core import output, sources

READERS = {  # source -> its reader; the names of `config/sources.yaml`, and the kinds of pages that belong to `page`
    "arxiv": ("papers", "Papers"), "huggingface": ("papers", "Papers"), "openalex": ("research", "Research"), "semanticscholar": ("research", "Research"),
    "crossref": ("books", "Books"), "openlibrary": ("books", "Books"), "wikidata": ("wikidata", "Wikidata"),
    "hackernews": ("hackernews", "HackerNews"), "bluesky": ("bluesky", "Bluesky"), "stackexchange": ("stackexchange", "StackExchange"), "github": ("github", "GitHub"),
    "podcast": ("podcast", "Podcast"), "page": ("web", "Web"), "feed": ("rss", "RSS"), "forum": ("forum", "Forum"), "document": ("document", "Document"),
}
VERBS = ("search", "profile", "list", "fetch")


def main(argv: list[str] | None = None) -> None:
    from importlib import import_module
    words = list(sys.argv[1:] if argv is None else argv)
    usage = f"fsh read <source> {'|'.join(VERBS)} <what> [--ingest]; sources: {', '.join(READERS)}"
    if not words or words[0] in ("-h", "--help"):
        print(usage)
        sys.exit(0 if words else 2)
    source, rest = words[0], words[1:]
    if source not in READERS:
        entry = sources.entries().get(source)
        why = f"{source} is a site with a warning: no plain request goes there" if entry and entry.own else f"no open source is called `{source}`"
        output.begin()
        return output.fail("read", "USAGE", why, usage)
    module, name = READERS[source]
    from fsh.core.platform import run_platform_cli
    if source == "semanticscholar" and rest[:1] == ["search"] and not any(a.startswith("--provider") for a in rest):
        rest += ["--provider", "s2"]
    run_platform_cli(getattr(import_module(f"fsh.adapters.{module}"), name)(), argv=rest)
