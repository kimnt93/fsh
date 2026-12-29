"""`fsh` (and the old name `finsocnet`): entry point (specs/07 §1).

`fsh <group> <verb>` and `fsh kb <group> <verb>` are the commands of the database: `kb` describes the caller and lets the helper process
(`fsh/daemon.py`) or this one (`fsh/run.py`) answer. The other commands have parsers of their own. Nothing is imported before it is needed."""

from __future__ import annotations

import os
import signal
import sys
import time

TYPE_CHECKING = False  # as in `typing`, which `fsh --help` does without
if TYPE_CHECKING:
    from fsh.run import Ctx

if hasattr(signal, "SIGPIPE"):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)

PASSTHROUGH = {
    "eval": ("fsh.core.eval_cli", "main"),
    "browser": ("fsh.commands.browser", "main"),
    "explore": ("fsh.core.user_cli", "explore_main"),
    "persons": ("fsh.core.user_cli", "persons_main"),
    "feedback": ("fsh.core.user_cli", "feedback_main"),
    "daemon": ("fsh.commands.daemon", "main"),
    "dashboard": ("fsh.commands.dashboard", "main"),  # a server for the owner's browser; it runs until Ctrl-C
    "home": ("fsh.core.home", "main"),
    "site": ("fsh.commands.site", "main"),  # it asks the user in a terminal, and shows switches that change without a word to the helper process
    "forget": ("fsh.commands.forget", "main"),  # it asks the user in a terminal, and ends the helper process
    "agent": ("fsh.commands.agent", "main"),  # it starts a browser and an agent program, and waits up to 15 minutes
    "read": ("fsh.commands.read", "main"),  # it waits for its turn, up to minutes
}
# The groups of `fsh kb --help` that need no `kb`. `skill` keeps it: a person's rulebook is `fsh rulebook` now.
GROUPS = ("init migrate backup doctor stats audit query taxonomy schema prune run lesson feedback source content vocab card citation decision "
          "person review rulebook queue search graph timeline seen embed translate gap history").split()


# --- the commands of the database -----------------------------------------------------------------------

def _is_kb(words: list[str]) -> bool:
    if words[:1] == ["feedback"]:  # `fsh feedback card 12 +1` is the short form
        return words[1:2] in (["add"], ["list"], ["handle"])
    return bool(words) and (words[0] == "kb" or words[0] in GROUPS)


def _with_full_db(argv: list[str]) -> list[str]:
    """`--db` as a full path: what a relative one counts from depends on settings of this process."""
    from fsh.core import config
    out = list(argv)
    for i, a in enumerate(out):
        if a.startswith("--db="):
            out[i] = f"--db={config.db_path(a[5:])}"
        elif a == "--db" and out[i + 1:] and not out[i + 1].startswith("-"):
            out[i + 1] = str(config.db_path(out[i + 1]))
    return out


def _stdin() -> str:
    if sys.stdin is None:  # closed by the caller
        return ""
    raw = getattr(sys.stdin, "buffer", None)
    return raw.read().decode("utf-8", "surrogateescape") if raw else sys.stdin.read()


def caller(argv: list[str], ui: bool) -> Ctx:
    """What `argv` may know of this process. The one place that reads the environment for the commands of the database."""
    from fsh.core import config
    from fsh.daemon import terminal_width  # the one of `_help.py`, without its argparse
    from fsh.run import Ctx, wants_stdin
    return Ctx(db=str(config.db_path()), home=str(config.data_dir()), cwd=os.getcwd(), provider=config.setting("EMBED_PROVIDER") or "",
               model=config.setting("EMBED_MODEL") or "", run_id=config.env_run_id(), ui=ui, width=terminal_width(),
               now=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), stdin=_stdin() if wants_stdin(argv) else None, caller=asks())


def asks() -> str:
    """Who asks: a person in a terminal, a locked session, or an agent."""
    from fsh.core import caller as who
    return who.judge(who.look())[0]


def kb(argv: list[str]) -> None:
    """Answer a command of the database and leave with its exit code."""
    from fsh import daemon
    from fsh.core import config, output
    from fsh.run import reads, run
    ui = "--ui" in argv or output.ui_enabled()  # global: any command can print for humans instead of JSON
    try:
        argv = _with_full_db([a for a in argv if a != "--ui"])
        ctx = caller(argv, ui)
    except output.CliError as e:  # a setting that names no database
        output.fail("kb", e.code, e.message, e.hint)
        return
    reads_only = reads(argv)
    if not reads_only:
        output.setup_logging(config.log_level())  # migrations and downloads say what they do
    reply = (daemon.ask(argv, ctx) if reads_only else None) or run(argv, ctx)
    sys.stderr.write(reply.err)
    sys.stdout.write(output.for_stdout(reply.out))
    sys.stdout.flush()
    if reply.code:
        sys.exit(reply.code)


# --- the others -----------------------------------------------------------------------------------------

def print_stats() -> None:
    from fsh.core import config, outside
    if not config.db_path().exists():
        print("No database yet. Create it with: fsh kb init")
        return
    conn = outside.opened(config.db_path(), asks())
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'agent_runs'").fetchone():
            print("The database is on the v1 schema. Migrate it with: fsh kb migrate")
            return
        t = lambda q: conn.execute(q).fetchone()[0]
        print("=" * 72)
        print("FSH KNOWLEDGE BASE")
        print("=" * 72)
        print(f"  Persons: {t('SELECT COUNT(*) FROM persons WHERE status = \'active\''):,}   Sources: {t('SELECT COUNT(*) FROM sources'):,}   Contents: {t('SELECT COUNT(*) FROM contents'):,}")
        print(f"  Active cards: {t('SELECT COUNT(*) FROM knowledge_cards WHERE status = \'active\''):,}   Citations: {t('SELECT COUNT(*) FROM card_citations'):,}   Rulebooks: {t('SELECT COUNT(*) FROM person_skills'):,}")
        print(f"  Open gaps: {t('SELECT COUNT(*) FROM knowledge_gaps WHERE status = \'open\'')}   Queue pending: {t('SELECT COUNT(*) FROM explore_queue WHERE status = \'pending\'')}")
        print("\nContents by status:")
        for r in conn.execute("SELECT process_status, COUNT(*) c FROM contents GROUP BY 1 ORDER BY c DESC"):
            print(f"  - {r[0]:<18}: {r[1]:,}")
        print("\nTop persons by cards:")
        for r in conn.execute("SELECT p.canonical_name, s.cards FROM person_stats s JOIN persons p ON p.id = s.person_id WHERE s.cards > 0 ORDER BY s.cards DESC LIMIT 10"):
            print(f"  - {r[0]:<28}: {r[1]}")
        print("=" * 72)
    finally:
        conn.close()


def print_skills(skill_type: str | None = None) -> None:
    from fsh.skills import list_all_skills
    rows = list_all_skills(skill_type=skill_type)
    print("=" * 100)
    print(f"{'Skill':<30} | {'Type':<9} | {'Version':<9} | {'Description':<45}")
    print("-" * 100)
    for s in rows:
        print(f"{s['name'][:29]:<30} | {s['type']:<9} | {s['version'][:9]:<9} | {s['description'][:44]:<45}")
    print("=" * 100)
    print(f"Total: {len(rows)} skills ({sum(r['type'] == 'core' for r in rows)} core, {sum(r['type'] == 'installed' for r in rows)} installed).")


def print_strategy(name: str) -> int:
    from fsh.core import config, outside, person_skills, persons
    from fsh.core.output import CliError
    conn = outside.opened(config.db_path(), asks())
    try:
        found = persons.named(conn, name)
        if len(found) > 1:  # never the first one: a name says too little
            print(f"{name!r} may be one of {len(found)} people; give the id:\n" + "\n".join(f"  {p['id']}  {p['name']}" for p in found), file=sys.stderr)
            return 2
        pid = found[0]["id"] if found else None
        if not pid:
            print(f"No person matches {name!r}. List them with: fsh kb person list", file=sys.stderr)
            return 5
        try:
            print(person_skills.render_markdown(conn, persons.resolve_id(conn, pid)))
        except CliError as e:
            print(f"{e.message}. {e.hint or ''}", file=sys.stderr)
            return 5
        return 0
    finally:
        conn.close()


def main() -> None:
    try:
        _main()
    except Exception as e:
        from fsh.core import output
        if not isinstance(e, output.CliError):
            raise
        output.fail("fsh", e.code, e.message, e.hint)


def _main() -> None:
    words = [a for a in sys.argv[1:] if a != "--ui"]
    if _is_kb(words):
        return kb(sys.argv[1:])
    if "--ui" in sys.argv:
        from fsh.core import output
        sys.argv[:] = [sys.argv[0], *output.take_ui(sys.argv[1:])]
    if words and words[0] in PASSTHROUGH:
        import importlib
        mod, fn = PASSTHROUGH[words[0]]
        getattr(importlib.import_module(mod), fn)(words[1:])
        return

    import argparse

    from fsh.commands._help import PlainHelp, terminal_width
    look = {"formatter_class": lambda prog: PlainHelp(prog, width=(terminal_width() or 80) - 2)}
    parser = argparse.ArgumentParser(prog="fsh", **look, description="fsh: agent-operated knowledge network (SQLite + FTS5 + embeddings, Knowledge Cards). Every command prints one JSON envelope; add --ui for a human terminal view.",
                                     epilog=f"Commands of the database, also as `fsh kb …` (help: fsh kb --help): {', '.join(GROUPS)}. `fsh rulebook` is a person's rulebook, the old `fsh kb skill`.")
    sub = parser.add_subparsers(dest="cmd", parser_class=lambda **kw: argparse.ArgumentParser(**look, **kw))
    for name, help_ in [("kb", "Database CLI: runs, contents, cards, vocabulary, persons, queue (fsh kb --help)"), ("eval", "Evaluation sets: prepare inputs, score agent outputs"),
                        ("browser", "The browser of fsh, a Firefox of its own: install | doctor"), ("site", "Sites with a warning: list | steps | warning | off; on | import | logout | resume | allow | add only you, in a terminal"),
                        ("agent", "An agent program reads with the tools of fsh and nothing else: read | cards | run | check | use | sessions"),
                        ("read", "Read an open source: read <source> search | profile | list | fetch <what> [--ingest]"), ("explore", "Add a seed to the exploration queue: explore add <target>"),
                        ("persons", "Review uncertain person matches: persons review"), ("feedback", "Record feedback: feedback <type> <id> <+1|-1> [comment]"), ("search", "Search everything (alias of kb search); add --ui for a terminal view"), ("daemon", "The helper process that answers reading commands fast: daemon status | stop"),
                        ("home", "Which home folder and database are used, and why; `home move` copies them to another folder")]:
        sub.add_parser(name, help=help_)
    sub.add_parser("dashboard", help="Your knowledge in the browser, on this computer alone: it only shows, and opens with the link that this prints")
    sub.add_parser("tui", help="Terminal UI over the v2 data")
    sub.add_parser("stats", help="Counts and distributions (alias of kb stats); add --ui for tables")
    sk = sub.add_parser("skills", help="Core vs installed skills")
    sk.add_argument("--type", choices=["core", "installed"])
    st = sub.add_parser("strategy", help="Print a person's rulebook")
    st.add_argument("name")
    inst = sub.add_parser("install", help="Register slash commands and link skills in AI harnesses")
    inst.add_argument("harness", nargs="?", default="all", choices=["claude", "omp", "pi", "hermes", "codex", "openclaw", "shared", "all"])
    inst.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()

    if args.cmd == "tui":
        from fsh.tui import run_tui
        run_tui()
    elif args.cmd is None:
        print_stats()
    elif args.cmd == "skills":
        print_skills(args.type)
    elif args.cmd == "strategy":
        sys.exit(print_strategy(args.name))
    elif args.cmd == "install":
        from fsh.installer import install_harness
        install_harness(args.harness, uninstall=args.uninstall)


if __name__ == "__main__":
    main()
