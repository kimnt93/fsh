"""The commands of the database, one module per group. A module is imported only when one of its commands is called."""

from __future__ import annotations

TYPE_CHECKING = False  # as in `typing`, which `fsh --help` does without
if TYPE_CHECKING:
    import argparse

# In the order of `fsh kb --help`: the module of each group or single command, and its help.
TABLE: dict[str, tuple[str, str]] = {
    "init": ("db", "create the database and run migrations"),
    "migrate": ("db", "apply pending migrations"),
    "backup": ("db", "copy the database"),
    "doctor": ("db", "health check"),
    "stats": ("report", "counts and distributions"),
    "audit": ("report", "completeness and provenance report (cards without a fetched source, thin links, people without cards, backlog)"),
    "query": ("query", "read-only SELECT over the database (the only sanctioned way to read what other commands do not show)"),
    "taxonomy": ("report", "the static classifications (people, cards, content, sources, skills, vocabulary) with counts; unlisted values go to `other`"),
    "schema": ("query", "tables and columns (add --table T for types)"),
    "prune": ("db", "prune cache files and old rows (01 §4)"),
    "run": ("run", "agent runs"),
    "lesson": ("lesson", "lessons learned"),
    "feedback": ("feedback", "user feedback"),
    "source": ("source", "sources"),
    "content": ("content", "contents and segments"),
    "vocab": ("vocab", "controlled vocabulary"),
    "card": ("card", "knowledge cards"),
    "citation": ("citation", "citations"),
    "decision": ("decision", "dedup decisions"),
    "person": ("person", "canonical persons"),
    "review": ("review", "whom a text means, when the data do not prove it: list the questions, decide them"),
    "skill": ("rulebook", "person rulebooks"),
    "queue": ("queue", "exploration queue"),
    "search": ("search", "search cards, content text, persons and rulebooks together (semantic + lexical), filter, rank"),
    "graph": ("graph", "who says what, who agrees and disagrees: the neighbours of a card, person, term or content"),
    "timeline": ("graph", "month by month: new quotes for and against, and the support at its end"),
    "seen": ("seen", "items the explorers have looked at (specs/11-explore-visited-open-topics.md)"),
    "embed": ("embed", "semantic search index (specs/10-semantic-search.md)"),
    "translate": ("translate", "English translations of segments (done by the agent)"),
    "gap": ("gap", "knowledge gaps"),
    "history": ("history", "browsing history triage"),
}
SINGLE = ("init", "migrate", "backup", "doctor", "stats", "audit", "query", "taxonomy", "schema", "prune", "search", "graph", "timeline")  # commands without a verb


def _fill(name: str, parser: argparse.ArgumentParser, width: int) -> None:
    from importlib import import_module

    from fsh.commands._call import Leaves
    leaves = Leaves(parser, name, width)
    module = import_module(f"fsh.commands.{TABLE[name][0]}")
    getattr(module, name if name in SINGLE else "add")(leaves)


def parser_of(name: str, width: int = 80) -> argparse.ArgumentParser:
    """The parser of one group, without the others."""
    from fsh.commands._call import Parser
    p = Parser(prog=f"fsh kb {name}", width=width)
    _fill(name, p, width)
    return p


def whole_parser(width: int = 80, fill: bool = True) -> argparse.ArgumentParser:
    """The parser of `fsh kb` with every group; with `fill=False` it knows their names only: enough for its help and its errors."""
    from fsh.commands._call import Parser
    root = Parser(prog="fsh kb", description="fsh database CLI (SQLite + FTS5)", width=width)
    groups = root.add_subparsers(dest="group", required=True, parser_class=Parser)
    for name, (_, help_) in TABLE.items():
        p = groups.add_parser(name, help=help_, width=width)
        if fill:
            _fill(name, p, width)
    return root
