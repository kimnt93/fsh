"""`fsh improve …`: are the cards of the agents right, and what follows when they are not (`fsh/core/drift.py`).

`status` and `next` answer with numbers, names and commands. `take-back` is for the user alone, in a terminal: it takes many cards away in one step."""

from __future__ import annotations

import json
import sys
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core import config, drift, gate, mistakes, outside, runs, versions
from fsh.core.caller import caller
from fsh.core.db import Connection, has
from fsh.core.ids import utc_now
from fsh.core.output import CliError, Result

LINE, MINUTES = 90, 10  # percent of the cards that have to be right, and the owner's minutes for 100 new cards
NOTHING = {"line": LINE, "periods": [], "versions": [], "gates": [], "owner_minutes": [], "minutes_limit": MINUTES, "minutes_per_100_cards": 0, "broken": [], "paused_sources": []}


def _reader(who: str) -> Connection:
    if not config.db_path().exists():
        raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
    return outside.opened_to_read(config.db_path(), who)


def _gates() -> list[dict[str, Any]]:
    """The records that lie in this fsh, the newest first. One that is not in its form is left out: it lets no version count either."""
    out = []
    for path in sorted((config.repo_root() / "evals" / "gates").glob("*.json")):
        try:
            r = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if gate.in_form(r):
            out.append({"skill": r["skill"], "version": r["new"], "at": r["at"], "wins": r["wins"], "losses": r["losses"], "cases": r["cases"], "mistake": r["mistake"], "passed": r["passed"]})
    return sorted(out, key=lambda r: (r["at"], r["skill"], r["version"]), reverse=True)


def status(who: str = "") -> Result:
    """What the page Improvement shows. It changes nothing."""
    from fsh.commands import site
    who = who or caller()
    conn = _reader("session")  # sees everything, and answers with numbers
    try:
        if not has(conn, "samples"):
            return Result(NOTHING, ["this database is older than the samples of the cards: `fsh kb migrate` brings it up to date; it makes a backup first"])
        made, periods = drift.made_by(conn), drift.periods(conn)
        rows = [{**{k: r[k] for k in ("skill", "version", "state", "since", "why")}, "cards": made.get(r["version"], 0) if r["skill"] == "fsh-cards" else 0}
                for r in conn.execute("SELECT skill, version, state, since, why FROM skill_versions ORDER BY skill, since DESC, version")]
        minutes, share = drift.owner_minutes(conn, utc_now())
        calls = {r[0]: r[1] for r in conn.execute("SELECT kind, SUM(calls) FROM agent_sessions GROUP BY kind ORDER BY kind")}
        sample = drift.next_sample(conn)
    finally:
        conn.close()
    conn = _reader(who)  # the title of a source is the word of a stranger
    try:
        paused = drift.paused_sources(conn)
    finally:
        conn.close()
    last = {p["skill"]: p for p in periods}
    below = [f"{p['skill']}, {p['from']} to {p['to']}: {p['right']} of {p['judged']} were right, and {LINE} of 100 are wanted" for p in last.values() if 100 * p["right"] < LINE * p["judged"]]
    return Result({**NOTHING, "periods": periods, "versions": rows, "gates": _gates(), "owner_minutes": minutes, "minutes_per_100_cards": share, "broken": site.broken(), "paused_sources": paused, "calls": calls,
                   "next_sample": sample and {k: sample[k] for k in ("cards_missing", "day")}}, below)


def next_() -> Result:
    """The first step that an agent can do, and what waits for the owner."""
    from fsh.commands import site
    conn = _reader("session")
    try:
        drift.must_have(conn)
        last, due = drift.last_sample(conn), drift.next_sample(conn)
        lesson = conn.execute("SELECT MAX(created_at) FROM lessons WHERE skill = 'fsh-cards'").fetchone()[0] or ""
        step = None
        if name := next((s for s in site.to_learn() if not drift.tried_today(conn, s)), None):
            step = {"what": f"the marks by which {name} is read are broken or due for a check", "command": f"fsh site learn {name}"}
        elif drift.for_judge(conn) or due and due["why"]:
            step = {"what": "the cards of a sample are not judged yet", "command": "fsh improve judge"}
        elif last and last["last_wrong_at"] and last["last_wrong_at"] > lesson:
            step = {"what": f"no lesson was drawn from the wrong cards of the last sample: {', '.join(f'{n} {cause}' for cause, n in last['wrong'].items())}",
                    "command": "fsh lesson add --skill fsh-cards --kind instruction --observation '<what goes wrong>' --proposal '<what the page should say>' --run <id>"}
        out = {"step": step, "waits_for_the_user": _waits(conn), "last_sample": last and {k: last[k] for k in ("drawn_at", "judged", "wrong")}, "next_sample": due and {k: due[k] for k in ("new_cards", "cards_missing", "day")}}
    finally:
        conn.close()
    return Result(out)


def _waits(conn: Connection) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for skill in versions.PAGES:
        rows = {r["version"]: r for r in map(dict, conn.execute("SELECT * FROM skill_versions WHERE skill = ? ORDER BY since, version", (skill,)))}
        now, pages = versions.in_use(rows), versions.on_disk(skill)
        here = versions.version_of(pages) if pages else None
        if now and rows[now]["state"] == "frozen":
            out.append({"what": f"version {now} of {skill} is stopped: {rows[now]['why']}", "command": f"fsh skill activate {skill} {now}"})
        if now and here and here != now and (here not in rows or rows[here]["state"] == "draft") and not gate.has_passed(skill, now, here):
            if skill not in gate.SKILLS:
                out.append({"what": f"the changed pages of {skill} wait", "command": f"fsh skill activate {skill}"})
            elif not gate.has_failed(skill, now, here):
                newest = next(iter(mistakes.there_are(conn, skill)), None)
                out.append({"what": f"the changed pages of {skill} wait for their gate" + ("" if newest else "; there is no mistake yet that it could repair"),
                            "command": f"fsh skill gate {skill} --mistake {newest.number}" if newest else f"fsh skill gate {skill}", "mistake": newest.number if newest else None})
    if cards := len(drift.for_owner(conn)):
        out.append({"what": f"{cards} cards to check, on the page Review", "command": "fsh dashboard", "cards": cards})
    return out


def judge(args: Any) -> Result:
    from fsh.commands import agent
    return agent.judge(args.run)


def _take_back(args: Any) -> Result:
    """Only the user: first who sits there, then what it would do, then the name."""
    from fsh.commands import site
    from fsh.commands.agent import _conn
    from fsh.core.user_cli import _user_run
    what = drift.taken(args.what)
    try:
        site.person_only()
    except CliError as e:
        raise CliError(e.code, "only the user takes cards back, in a terminal, and types the name", f"show the user this command, for a terminal of their own: `fsh improve take-back {what}{' --undo' if args.undo else ''}`") from None
    conn, name = _conn(), what.site or what.skill
    try:
        if args.undo:
            row = drift.last_take_back(conn, what)
            site.typed(name, f"On {row['at'][:10]} you took back {what}: {row['quotes']} quotes were withdrawn and {row['cards']} cards suspended.\nNow they come back, but for those that somebody has decided about since. "
                             + ("The site is read again once its marks were learned." if what.site else f"The version stays stopped until you type `fsh skill activate {what.skill} {what.version}`."))
            work = lambda rid: drift.undo(conn, what, rid)  # noqa: E731
        else:
            in_use = what.site is not None and site.steps_in_use(what.site, int(what.version))
            told = drift.before(conn, what, in_use)
            after = ("It is the version in use: no cards are made until you activate a version." if told["state"] == "active" and not what.site else "The version is stopped and stores nothing more." if not what.site else
                     "The site is read by these marks now: they count as broken, and it is learned again before it is read." if in_use else "The site is read by other marks now, and goes on.")
            site.typed(name, f"You take back what came by {what}: {told['quotes']} quotes of {told['cards']} cards are withdrawn.\n{told['suspended']} cards rest on them alone and are suspended; {told['stay']} have another quote and stay.\n"
                             f"{after}\n`fsh improve take-back {what} --undo` brings all of it back.")
            work = lambda rid: drift.take_back(conn, what, rid, in_use, lambda: site.steps_taken_back(what.site or "", int(what.version)), told)  # noqa: E731
        rid = _user_run(conn, "finsocnet-cli", f"improve take-back {what}{' --undo' if args.undo else ''}")
        try:
            out = work(rid)
        except BaseException:
            runs.end_run(conn, rid, "failed")
            raise
        runs.end_run(conn, rid, "success", {"quotes": out["quotes"]})
        return Result(out, ["`fsh embed sync` makes the vectors of the cards that are back"] if args.undo and out["active_again"] else [])
    finally:
        conn.close()


def resume(args: Any) -> Result:
    """The user, or an agent outside a session: the row says who. A session has no command."""
    from fsh.commands.agent import _conn
    from fsh.core.user_cli import _user_run
    who, conn = caller(), _conn()
    try:
        mine = args.run is None and who == "person"
        rid = _user_run(conn, "finsocnet-cli", "improve resume") if mine else runs.resolve_run(conn, args.run)
        out: dict[str, Any] | None = None
        try:
            out = drift.resume(conn, args.source, "owner" if who == "person" else "agent", rid)
        finally:
            if mine:
                runs.end_run(conn, rid, "success" if out else "failed")
        return Result(out)
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh improve", description="Are the cards of the agents right, and what follows when they are not: samples that are judged, the stop of a version, its cards taken back, and sources that bring nothing.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    s = sub.add_parser("status", help="how many of the judged cards were right, the versions and their tests, the user's minutes, what is broken and what is paused")
    n = sub.add_parser("next", help="the first step that an agent can do now, and what waits for the user")
    j = sub.add_parser("judge", help="a locked session judges the cards that were drawn; `fsh agent run` does it by itself")
    j.add_argument("--run", type=int, help="work under this run; without it the session gets one of its own")
    t = sub.add_parser("take-back", help="only you, in a terminal: withdraw what a version has brought, and suspend the cards that rest on it alone")
    t.add_argument("what", help="fsh-cards:<version>, or fsh-read/<site>:<version> for what was read by one version of the marks of a site")
    t.add_argument("--undo", action="store_true", help="bring back what the last take-back of it has taken")
    r = sub.add_parser("resume", help="read a source again that was paused because its last 20 texts brought no new card")
    r.add_argument("source", help="as `fsh improve status` names it: the id of a source, or <site>/<author>")
    r.add_argument("--run", type=int)
    for q in (s, n, j, t, r):
        q.add_argument("--format", choices=["json", "text"], default="json")
    try:
        _run("improve", p, list(sys.argv[1:] if argv is None else argv), lambda args: {"status": lambda a: status(), "next": lambda a: next_(), "judge": judge, "take-back": _take_back, "resume": resume}[args.cmd](args))
    except KeyboardInterrupt:  # the session has ended in good order
        sys.exit(130)
