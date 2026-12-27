"""User-facing commands on the remote host: `fsh explore add`, `fsh persons review`, `fsh feedback` (specs/07 §1)."""

from __future__ import annotations

import sys
import time
from statistics import median
from typing import Any

from fsh.core import caller, config, dispatch, output, outside, persons, queue, runs
from fsh.core.ids import parse_since
from fsh.core.output import CliError, Result
from fsh.commands._script import _Parser, _run


def _conn() -> Any:
    if not config.db_path().exists():
        raise CliError("NOT_FOUND", "database does not exist", "run `fsh kb init`")
    return outside.opened(config.db_path(), caller.caller())


def _user_run(conn: Any, skill: str, goal: str) -> int:
    return runs.start_run(conn, skill, goal, "manual", "user")


def explore_main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh explore")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    a = sub.add_parser("add")
    a.add_argument("target", help="URL, @handle, person id or free-text query")
    a.add_argument("--priority", type=float, default=0.95)
    a.add_argument("--platform")
    a.add_argument("--reason")
    a.add_argument("--person", action="store_true", help="the target is a person's profile: the agent explores the whole person (skill person-explorer)")
    a.add_argument("--format", choices=["json", "text"], default="json")
    sub.add_parser("show").add_argument("--limit", type=int, default=20)

    def handler(args) -> Result:
        conn = _conn()
        try:
            if args.cmd == "show":
                return Result({"items": queue.list_items(conn, "pending", args.limit)})
            known = {r[0] for r in conn.execute("SELECT id FROM persons")}
            c = dispatch.classify(args.target, known)
            rid = _user_run(conn, "finsocnet-cli", f"explore add {args.target[:80]}")
            res = queue.add(conn, {"target": args.target, "target_kind": c["target_kind"], "platform": args.platform or c["platform"], "action": "profile" if args.person else c["action"], "origin": "user",
                                   "origin_ref": "person-explore" if args.person else None,
                                   "priority": args.priority, "reason": args.reason or ("explore this person" if args.person else "added by the user")}, rid)
            runs.end_run(conn, rid, "success", {"queued": res["id"]})
            return Result({**res, "classified_as": c})
        finally:
            conn.close()

    _run("explore", p, list(sys.argv[1:] if argv is None else argv), handler)


# --- the owner answers what an agent has proposed (issue 20) ----------------------------------------------------------------

KEYS = {"n": "new", "f": "no-person", "s": "owner"}
SAYS = {"same": "the same person", "new": "somebody new", "not-same": "not this person", "no-person": "a firm or a channel, no person"}
DONE = (EOFError, KeyboardInterrupt, OSError)  # the end of the input, Ctrl-C, or the terminal is gone


def _show(text: Any = "", end: str = "\n") -> None:
    """A line in the terminal. The words come from sources, so nothing in them may move the cursor or turn the line around."""
    print("".join(c if c.isprintable() else " " for c in str(text)), end=end, flush=True)


def _facts(given: dict[str, Any], leave: tuple[str, ...] = ()) -> str:
    def flat(v: Any) -> str:
        if isinstance(v, dict):
            return " ".join(f"{k} {flat(x)}" for k, x in v.items())
        return ", ".join(map(flat, v)) if isinstance(v, list) else str(v)
    return "; ".join(f"{k.replace('_', ' ')}: {flat(v)}" for k, v in given.items() if v and k not in leave)


def _show_question(q: dict[str, Any], left: int) -> None:
    about, m = q["about"], q["mention"]
    row = q.get(about) or {}
    _show()
    _show(f"--- question {q['id']}, {left} to go, {q['cards']} cards ---")
    if about == "mention":
        _show(f"Whom does this mean?  {m.get('name') or m.get('handle') or m.get('account_id') or ''}")
    elif about == "appearance":
        _show(f"Is this {row['name']}, as {row['role']} of {row.get('title') or row.get('content_id') or row.get('source_id')}?")
    else:
        _show(f"Is this page {row['name']}'s?  {row['url']}")
    for line in (_facts(m, ("name",)), _facts(row, ("id", "person_id", "name", "title", "role") if about == "appearance" else ("id", "person_id", "name", "url")), q.get("why")):
        if line:
            _show(f"  {line}")
    for t in q.get("examples") or ([{"url": row.get("url"), "text": q["text"]}] if "text" in q else []):
        _show(f"  in: {(t.get('text') or {}).get('title') or t.get('title') or ''} {t.get('url') or ''}".rstrip())
        for line in ((t.get("text") or {}).get("around"), _facts(t.get("text") or {}, ("title", "around"))):
            if line:
                _show(f"      {line}")
    for i, c in enumerate(q["candidates"], 1):
        names = c["known"].get("names") or [c["who"]]
        _show(f"  {i}  {names[0]}  ({c['who']})")
        for line in (_facts({**c["known"], "names": names[1:]}), _facts({"for": c.get("speaks_for"), "against": c.get("speaks_against")})):
            if line:
                _show(f"       {line}")


def _somebody(conn: Any) -> str | None:
    """Another known person, by the id or by a part of the name. None: back to the question."""
    while text := input("Who? The id or a part of the name, Enter to go back: ").strip():
        found = persons.list_persons(conn, search=text, limit=9, sort="name")
        for i, p in enumerate(found, 1):
            _show(f"  {i}  {p['canonical_name']}  ({p['id']}) {p['affiliation'] or ''}")
        if any(p["id"] == text for p in found):
            return text
        if not found:
            _show("  nobody")
        elif (n := input("Number, Enter to look again: ").strip()).isascii() and n.isdigit() and 1 <= int(n) <= len(found):
            return str(found[int(n) - 1]["id"])
    return None


def _key(conn: Any, q: dict[str, Any], again: bool = False) -> tuple[str, str | None] | None:
    """One key and Enter: the answer and whom it names. None: stop, or with `again` keep what was said. An unknown key asks once more."""
    row = q.get(q["about"]) if q["about"] != "mention" else None
    keys = {**{str(i): ("same", c["who"]) for i, c in enumerate(q["candidates"], 1)}, **{k: (a, None) for k, a in KEYS.items() if not (again and k == "s")}, **({"x": ("not-same", row["person_id"])} if row else {})}
    line = "  ".join([*(["a number: this person"] if q["candidates"] else []), "n somebody new", "f a firm or a channel", *(["x not this person"] if row else []), "m another known person", *([] if again else ["s leave it open", "q stop"])])
    _show(line)
    while True:
        try:
            said = input("Enter keeps your answer: " if again else "Your answer: ").strip().lower()
        except UnicodeDecodeError:
            said = "?"
        if again and not said or said == "q" and not again:
            return None
        if said == "m":
            if who := _somebody(conn):
                return "same", who
        elif said in keys:
            return keys[said]
        else:
            _show("That is none of the keys.")


def _ask_owner(conn: Any) -> dict[str, Any]:
    """Question by question, and after each answer the list is read again: one answer often settles a second question. Each is asked once."""
    rid: int | None = None
    seen: set[int] = set()
    took: list[int] = []
    answered = 0
    why = "answered in fsh persons review"
    try:
        while True:
            waiting = persons.for_owner(conn, seen, limit=1)
            if not waiting["reviews"]:
                break
            q = waiting["reviews"][0]
            _show_question(q, waiting["waiting"])
            began = time.monotonic()
            said = _key(conn, q)
            if said is None:
                break
            seconds = min(persons.MOST_SECONDS, int(time.monotonic() - began))
            hidden = persons.proposal(conn, q["id"])
            rid = rid or _user_run(conn, "finsocnet-cli", "persons review")
            try:
                persons.decide(conn, q["id"], said[0], why, person=said[1], by="owner", run_id=rid, seconds=seconds, shown=q)
            except CliError as e:
                _show(f"Not stored: {e.message}.")
                if e.code != "CONFLICT" or persons.for_owner(conn, seen, limit=1)["reviews"] == [q]:
                    seen.add(q["id"])  # the same question again would get the same reply
                continue
            seen.add(q["id"])
            took.append(seconds)
            answered += said[0] != "owner"
            if said[0] == "owner" or hidden is None or (hidden["answer"], hidden["person_id"]) == (said[0], said[1] if said[0] in ("same", "not-same") else None):
                continue
            who = f", {persons.name_of(conn, hidden['person_id'])} ({hidden['person_id']})" if hidden["person_id"] else ""
            _show(f"The agent said: {SAYS[hidden['answer']]}{who}. {hidden['ground']}: {hidden['reason']} [{hidden['quote']}]")
            if (other := _key(conn, q, again=True)) and other != said:
                try:
                    persons.decide(conn, q["id"], other[0], f"{why}, after the answer of the agent", person=other[1], by="owner", run_id=rid)
                except CliError as e:
                    _show(f"Not stored: {e.message}. Your first answer holds.")
    except DONE:
        pass
    left = persons.review_list(conn, limit=0)["waiting"]
    out = {"answered": answered, "left": left["owner"], "wait_for_an_agent": left["open"], "median_seconds": median(took) if took else None,
           "minutes_last_7_days": round(persons.owner_seconds(conn, parse_since("7d") or "") / 60, 1)}
    if rid:
        runs.end_run(conn, rid, "success", {"answered": answered})
    return out


def persons_main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh persons")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    r = sub.add_parser("review", help="for the user alone, in a terminal: answer the questions about people that an agent has looked at; without a terminal it only lists them")
    r.add_argument("--list", action="store_true", help="only list what waits for the user")
    r.add_argument("--limit", type=int, default=20, help="with --list: how many")
    r.add_argument("--confirm", type=int, metavar="APPEARANCE")
    r.add_argument("--reject", type=int, metavar="APPEARANCE")
    r.add_argument("--reassign", type=int, metavar="APPEARANCE")
    r.add_argument("--to", metavar="PERSON")
    r.add_argument("--format", choices=["json", "text"], default="json")

    def handler(args) -> Result:
        by_hand = next(((a, n) for a in ("confirm", "reject", "reassign") if (n := getattr(args, a)) is not None), None)
        terminal = bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())
        if by_hand and not terminal:
            raise CliError("USAGE", "only the user decides whom a text means, in a terminal", "an agent answers with `fsh review decide`")
        from fsh.commands.site import typed
        conn = _conn()
        try:
            if by_hand:
                typed("people", f"You decide as the owner: {by_hand[0]} appearance {by_hand[1]}{' to ' + args.to if args.to else ''}.\nThis holds until you take it back.")
                return Result(persons.review_appearance(conn, by_hand[1], by_hand[0], args.to, _user_run(conn, "finsocnet-cli", f"persons review {by_hand[0]}")))
            waiting = persons.review_list(conn, limit=0)["waiting"]
            if args.list or not terminal:
                return Result({"waiting": waiting, "reviews": persons.for_owner(conn, limit=max(0, args.limit))["reviews"], "hint": "the user answers them: `fsh persons review` in a terminal"})
            if not waiting["owner"]:
                return Result({"answered": 0, "left": 0, "wait_for_an_agent": waiting["open"]})
            typed("people", f"{waiting['owner']} questions about people wait for you; {waiting['open']} more wait for an agent first.\nYour answers hold until you take them back.")
            return Result(_ask_owner(conn))
        finally:
            conn.close()

    _run("persons", p, list(sys.argv[1:] if argv is None else argv), handler)


def feedback_main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh feedback")
    p.set_defaults(cmd="add")
    p.add_argument("target_type", choices=runs.FEEDBACK_TARGETS)
    p.add_argument("target_id")
    p.add_argument("rating", help="+1, -1 or 0")
    p.add_argument("comment", nargs="*")
    p.add_argument("--format", choices=["json", "text"], default="json")

    def handler(args) -> Result:
        conn = _conn()
        try:
            rating = {"+1": 1, "1": 1, "-1": -1, "0": 0}.get(args.rating)
            if rating is None:
                raise CliError("USAGE", "rating must be +1, -1 or 0")
            return Result({"feedback_id": runs.add_feedback(conn, args.target_type, args.target_id, rating, " ".join(args.comment) or None)})
        finally:
            conn.close()

    _run("feedback", p, list(sys.argv[1:] if argv is None else argv), handler)
