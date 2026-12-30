"""`fsh agent …`: an agent program reads a page or a stored text with the tools of fsh and nothing else (`fsh/agent/`).

Whoever asks gets numbers and codes, no word of a page. It answers in a process of its own, never in the helper process (DMN-R5)."""

from __future__ import annotations

import re
import sys
from typing import Any, Callable

from fsh.commands._script import _Parser, _run
from fsh.core import config, runs, versions
from fsh.core.db import Connection, has
from fsh.core.output import CliError, Result

SPAN = re.compile(r"(\d{1,4})(s|m|h)")


def _conn(who: str = "session") -> Connection:
    """`who`: for whom the rows are. What starts a session sees everything, and answers with numbers and codes."""
    from fsh.core import outside
    if not config.db_path().exists():
        raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
    conn = outside.opened(config.db_path(), who)
    if not has(conn, "agent_sessions"):
        conn.close()
        raise CliError("CONFLICT", "this database is older than the locked sessions", "`fsh kb migrate` brings it up to date; it makes a backup first")
    return conn


def seconds(text: str) -> int:
    m = SPAN.fullmatch(text)
    if not m or not 60 <= (n := int(m[1]) * {"s": 1, "m": 60, "h": 3600}[m[2]]) <= 86400:
        raise CliError("USAGE", "say how long, from 1m to 24h", "fsh agent run --for 30m")
    return n


def _with_run(conn: Connection, goal: str, program: str, model: str, run: int | None, work: Callable[[int], dict[str, Any]], skills: tuple[str, ...]) -> Result:
    """`work` in a run of its own, or in the one that the caller names. A warning says when other pages of its `skills` wait for the user."""
    from fsh.agent import loop
    rid = runs.resolve_run(conn, run) if run is not None else runs.start_run(conn, "fsh-agent", goal, program, model or "default")
    outcome, stats = "failed", None
    try:
        answer = work(rid)
        done = answer.get("sessions", [answer])
        outcome = "success" if all(a["stopped"] is None for a in done) else "partial"
        stats = {"sessions": len(done), "items": sum(a["items"] for a in done)}
        return Result(answer, loop.why_nothing(conn, done) + [w for s in skills if s not in answer.get("left_out", ()) for w in loop.follow(conn, s).warnings])
    finally:
        if run is None:
            runs.end_run(conn, rid, outcome, stats)


def read(args: Any) -> Result:
    from fsh.agent import loop
    from fsh.core import sites
    if (args.item is None) == (args.site is None) or args.item is not None and args.task or args.site and not args.task:
        raise CliError("USAGE", "say a site and what to read there, or an item of the queue", 'fsh agent read x "new posts about rates", or fsh agent read --item 812')
    conn = _conn()
    try:
        if args.item is not None:
            agent = loop.chosen()
            return _with_run(conn, f"read queue item {args.item}", agent.program, agent.model, args.run, lambda run: loop.read_item(conn, loop.take(conn, args.item, run), agent, run)[0], ("fsh-read",))
        site, task = sites.find(args.site, sites.added_hosts()), loop.task_of(args.task)
        agent = loop.chosen()
        return _with_run(conn, f"read {site.name}: {task}", agent.program, agent.model, args.run, lambda run: loop.read(conn, site, task, agent, run)[0], ("fsh-read",))
    finally:
        conn.close()


def cards(args: Any) -> Result:
    from fsh.agent import loop
    conn = _conn()
    try:
        agent = loop.chosen()
        return _with_run(conn, f"cards of {args.content}", agent.program, agent.model, args.run, lambda run: loop.cards(conn, args.content, agent, run), ("fsh-cards",))
    finally:
        conn.close()


def people(args: Any) -> Result:
    from fsh.agent import loop
    conn = _conn()
    try:
        agent = loop.chosen()
        return _with_run(conn, "answer questions about people", agent.program, agent.model, args.run, lambda run: loop.people(conn, agent, run), ("fsh-people",))
    finally:
        conn.close()


def judge(run: int | None) -> Result:
    """For `fsh improve judge`: a session judges the cards of the samples."""
    from fsh.agent import loop
    from fsh.core import drift
    conn = _conn()
    try:
        drift.must_have(conn)
        agent = loop.chosen()

        def work(rid: int) -> dict[str, Any]:
            loop.draw(conn, rid)
            return loop.judge(conn, agent, rid)
        return _with_run(conn, "judge the cards of the samples", agent.program, agent.model, run, work, ("fsh-improve",))
    finally:
        conn.close()


def run(args: Any) -> Result:
    from fsh.agent import loop
    span, conn = seconds(args.span), _conn()
    try:
        agent = loop.chosen()
        return _with_run(conn, f"read and make cards for {args.span}", agent.program, agent.model, None, lambda run: loop.go(conn, span, loop.chosen, run), tuple(versions.PAGES))
    finally:
        conn.close()


def check(args: Any) -> Result:
    from fsh.agent import check as checks
    from fsh.agent.programs import PROGRAMS
    if args.program and args.program not in PROGRAMS:
        raise CliError("USAGE", f"fsh knows no agent program `{args.program}`", f"one of {', '.join(PROGRAMS)}")
    out, warnings = [], []
    for name in [args.program] if args.program else PROGRAMS:
        try:
            c = checks.check(checks.look(name), args.model)
        except Exception as e:  # noqa: BLE001 - whatever is wrong with one program, the answers about the others stay
            if args.program:
                raise
            if isinstance(e, CliError) and e.code == "AGENT_MISSING":
                out.append({"program": name, "installed": False})
                continue
            reason = e.message if isinstance(e, CliError) else f"the trial of {name} broke off ({type(e).__name__})"  # its own words could be those of the program
            out.append({"program": name, "installed": True, "passed": False, "reason": reason})
            warnings.append(f"{name} cannot be used: {reason}")
            continue
        out.append({"program": name, "installed": True, "version": c.version, "model": c.model or "default", "passed": c.passed, "seconds": c.seconds, "tried": c.tried, "effects": c.effects, "own_tools_left": c.offered,
                    "reached": c.reached, **({"notes": n} if (n := PROGRAMS[name].notes) else {})})
        if not c.passed:
            warnings.append(f"{name} {c.version} cannot be locked and starts no session")
    return Result({"programs": out}, warnings)


def use(args: Any) -> Result:
    from fsh.agent import loop
    c = loop.use(args.program, args.model, args.key_from)
    return Result({"program": c.program, "version": c.version, "model": c.model or "default", "key_from": args.key_from or None, "passed": c.passed})


def sessions(args: Any, who: str = "") -> Result:
    from fsh.core.caller import caller
    conn = _conn(who or caller())
    try:
        rows = conn.execute("SELECT * FROM agent_sessions ORDER BY id DESC LIMIT ?", (max(1, args.limit),)).fetchall()
        return Result({"sessions": [dict(r) for r in rows]})
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh agent", description="An agent program reads a page or a stored text with the tools of fsh and nothing else: no shell, no files, no web. It answers with numbers and codes, never with words of a page.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    r = sub.add_parser("read", help='read a site that is on: read x "new posts about rates", or read --item 812')
    r.add_argument("site", nargs="?", help="its name in `fsh site list`, or an open source")
    r.add_argument("task", nargs="?", help="what to read there")
    r.add_argument("--item", type=int, help="an item of the queue instead")
    c = sub.add_parser("cards", help="turn one stored text into cards")
    c.add_argument("content", help="the id of the text")
    e = sub.add_parser("people", help="answer up to 15 open questions of the review list: whom does a text mean? What it says waits for the user, but for somebody new to whom nobody is tied")
    for q in (r, c, e):
        q.add_argument("--run", type=int, help="work under this run; without it the session gets one of its own")
    w = sub.add_parser("run", help="one after the other, while nobody watches, in turn: the cards of a sample, a text without cards, an item of the queue, questions about people; before a site whose marks are broken or due for a check it works them out again, once a day")
    w.add_argument("--for", dest="span", required=True, metavar="30m", help="how long, 1m to 24h")
    k = sub.add_parser("check", help="try whether a program can be locked, against a stand-in on this computer; no text and no key goes to a provider")
    k.add_argument("program", nargs="?")
    k.add_argument("--model", default="", help="as the program calls it")
    u = sub.add_parser("use", help="choose the program for the sessions; it is checked first")
    u.add_argument("program")
    u.add_argument("--model", default="", help="as the program calls it; without it the one that the program takes by itself")
    u.add_argument("--key-from", default="", metavar="VARIABLE", help="the name of the variable that holds its key, when it does not use a login of its own")
    s = sub.add_parser("sessions", help="the last sessions: who read what, and how it ended")
    s.add_argument("--limit", type=int, default=20)
    for q in (r, c, e, w, k, u, s):
        q.add_argument("--format", choices=["json", "text"], default="json")
    try:
        _run("agent", p, list(sys.argv[1:] if argv is None else argv), lambda args: {"read": read, "cards": cards, "people": people, "run": run, "check": check, "use": use, "sessions": sessions}[args.cmd](args))
    except KeyboardInterrupt:  # the session has ended in good order
        sys.exit(130)
