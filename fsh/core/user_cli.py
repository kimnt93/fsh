"""User-facing commands on the remote host: `fsh explore add`, `fsh persons review`, `fsh feedback` (specs/07 §1)."""

from __future__ import annotations

import re
import sys
import time
from statistics import median
from typing import Any, Callable

from fsh.core import caller, config, dispatch, drift, output, outside, persons, queue, runs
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
    a.add_argument("--person", action="store_true", help="the target is a person's profile: the agent explores the whole person (skill fsh-people)")
    a.add_argument("--format", choices=["json", "text"], default="json")
    sub.add_parser("show").add_argument("--limit", type=int, default=20)

    def handler(args) -> Result:
        conn = _conn()
        try:
            if args.cmd == "show":
                from fsh.core import shown
                return Result({"items": shown.turned(queue.list_items(conn, "pending", args.limit), shown.hidden(conn))})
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


# --- the owner confirms what they have answered on the page of the dashboard (contract C15, issue 43) ----------------------------------------------

MOST_ANSWERS = 20
ONE_ANSWER = re.compile("([1-9][0-9]{0,17})[.]([0-9a-f]{12})=(?:(same|not-same):([a-z0-9]+(?:-[a-z0-9]+)*)|(new|no-person))(?:/(0|[1-9][0-9]{0,2}))?")


ONE_CARD = re.compile(f"([1-9][0-9]{{0,17}})[.]([0-9a-f]{{12}})=(?:(right|unclear)|(wrong):({'|'.join(drift.CAUSES)}))(?:/(0|[1-9][0-9]{{0,2}}))?")


def answers_of(text: str) -> list[persons.Answer]:
    """A list as the page writes it: `12.31af580e307d=same:ada-example/34 13.d8d19246a395=new/9`. With one part in another form, a question twice or more than 20
    nothing of it counts (DSH-R10)."""
    return _listed(text, ONE_ANSWER, lambda m, n, seconds: persons.Answer(n, m[2], m[3] or m[5], m[4], seconds))


def cards_of(text: str) -> list[drift.Answer]:
    """The same for the cards of the samples: `4711.31af580e307d=right/40 4712.d8d19246a395=wrong:quote` (contract C19, DSH-R12)."""
    return _listed(text, ONE_CARD, lambda m, n, seconds: drift.Answer(n, m[2], m[3] or m[4], m[5], seconds))


def _listed(text: str, form: re.Pattern[str], made: Callable[[re.Match[str], int, int | None], Any]) -> list[Any]:
    parts, out, wrong = text.split(" "), [], []
    for i, part in enumerate(parts[:MOST_ANSWERS + 1]):
        m = form.fullmatch(part)
        if not m or m[6] and int(m[6]) > persons.MOST_SECONDS:
            wrong.append({"path": f"/{i}", "problem": "not in the form <number>.<mark>=<answer>[/<seconds>], with one space between two answers"})
        elif int(m[1]) in {a[0] for a in out}:
            wrong.append({"path": f"/{i}", "problem": f"question {m[1]} stands there twice"})
        else:
            out.append(made(m, int(m[1]), int(m[6]) if m[6] else None))
    if len(parts) > MOST_ANSWERS:
        wrong.append({"path": "/", "problem": f"more than {MOST_ANSWERS} answers"})
    if wrong:
        raise CliError("VALIDATION_ERROR", f"this is no list of answers, and nothing of it was stored: {wrong[0]['problem']}", "copy the whole command from the page Review of `fsh dashboard`", details=wrong)
    return out


def _words(text: Any, most: int = 60) -> str:
    """Words of a stranger in a line of answers: one flat piece. Brackets and two spaces side by side are left to what fsh says itself, so a name cannot look like the end of
    its line or like another answer."""
    flat = " ".join("".join(c if c.isprintable() and c not in "()[]" else " " for c in str(text)).split())
    return flat if len(flat) <= most else flat[:most - 1].rstrip() + "…"


def _in_words(conn: Any, a: persons.Answer, q: dict[str, Any]) -> str:
    """One answer in one line, from the store as it is now."""
    m, row = q["mention"], q.get(q["about"]) or {}
    called = next(filter(None, map(_words, (m.get("name") or "", m.get("handle") or "", m.get("account_id") or "", *(m.get("links") or []), row.get("url") or ""))), f"the {q['about']}")
    text = ", ".join(filter(None, (called, _words(m.get("affiliation") or ""))))
    who = persons.resolve_id(conn, a.person) if a.person else ""
    says = {"same": "is", "not-same": "is not"}.get(a.answer)
    said = f"{says} {f"{_words(persons.name_of(conn, who))} ({_words(who)})".lstrip()}" if says else {"new": "is somebody new", "no-person": "is a firm or a channel, no person"}[a.answer]
    return f"{a.review_id}  {text}  {said}   [{q['cards']} card{'' if q['cards'] == 1 else 's'}]"


def _forget_what_was_typed() -> None:
    """The word counts only when it is typed after the list was read. What was pasted with the command, a line end and the word behind it, waits in the terminal by now;
    a slow terminal may still be handing it over, so this waits until it is quiet."""
    import select
    import termios
    for _ in range(20):
        termios.tcflush(sys.stdin, termios.TCIFLUSH)
        if not select.select([sys.stdin], [], [], 0.2)[0]:
            return


def _store_answers(text: str) -> dict[str, Any]:
    answers = answers_of(text)
    return _confirmed(answers, "people", "answer{s} about people", "persons review --answers", lambda conn, a: _in_words(conn, a, persons.as_it_was(conn, a)), persons.has_proposals,
                      lambda conn, there, rid: persons.decide_all(conn, there, "answered on the page of fsh dashboard", rid), lambda conn: persons.review_list(conn, limit=0)["waiting"]["owner"])


CARD_SAYS = {"right": "is right", "unclear": "cannot be judged by its quote", "quote": "is wrong: the quote does not say it", "condition": "is wrong: a condition is missing or was added",
             "person": "is wrong: it names the wrong person", "worthless": "is wrong: nobody can use it"}


def _card_in_words(conn: Any, a: drift.Answer) -> str:
    card = drift.as_it_was(conn, a)["card"]
    return f"{a.number}  {_words(card['subject'])}: {_words(card['claim'], 120)}  {CARD_SAYS[a.cause or a.answer]}"


def store_cards(text: str) -> dict[str, Any]:
    """`fsh review decide --type sample --answers`: what the owner has said of the cards of a sample (contract C19)."""
    return _confirmed(cards_of(text), "cards", "answer{s} about cards", "review decide --type sample", _card_in_words, lambda conn: True, drift.answer_all, lambda conn: len(drift.for_owner(conn)))


def _confirmed(answers: list[Any], word: str, about: str, goal: str, in_words: Callable[[Any, Any], str], can: Callable[[Any], bool], store: Callable[[Any, list[Any], int], dict[str, Any]], left: Callable[[Any], int]) -> dict[str, Any]:
    """The order is what protects the owner: the form first, then who sits there, and only then a word of the store (DSH-R8, DSH-R10, DSH-R12)."""
    from fsh.commands.site import person_only, typed
    person_only()
    conn = _conn()
    try:
        there, failed = [], []
        _show()
        for a in answers:
            try:
                _show(in_words(conn, a))
                there.append(a)
            except CliError as e:
                if e.code != "CONFLICT" or not can(conn):
                    raise
                _show(f"{a[0]}  is not stored: {e.message}")
                failed.append({"id": a[0], "code": e.code, "message": e.message})
        if not there:
            raise CliError("CONFLICT", "none of these answers can be stored", "the page Review of `fsh dashboard` shows these questions as they are now", details=failed)
        _forget_what_was_typed()
        one = len(there) == 1
        typed(word, f"You decide as the owner: {len(there)} {about.format(s='' if one else 's')}. {'It holds' if one else 'They hold'} until you {'take' if word == 'people' else 'change'} {'it' if one else 'them'}{' back' if word == 'people' else ''}.")
        rid = _user_run(conn, "finsocnet-cli", goal)
        try:
            out = store(conn, there, rid)
        except BaseException:
            runs.end_run(conn, rid, "failed")
            raise
        runs.end_run(conn, rid, "success" if out["answered"] else "failed", {"answered": out["answered"]})
        failed += out["failed"]
        if not out["answered"]:
            raise CliError("CONFLICT", f"nothing was stored: {failed[0]['message']}", "the page Review of `fsh dashboard` shows these questions as they are now", details=failed)
        return {"answered": out["answered"], "failed": failed, "left": left(conn)}
    finally:
        conn.close()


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
    r.add_argument("--answers", metavar="LIST", help="store what you have answered on the page Review of `fsh dashboard`: the page writes this command, up to 20 answers at once")
    r.add_argument("--format", choices=["json", "text"], default="json")

    def handler(args) -> Result:
        if args.answers is not None:
            if args.list or args.to is not None or any(n is not None for n in (args.confirm, args.reject, args.reassign)):
                raise CliError("USAGE", "--answers stands alone")
            return Result(_store_answers(args.answers))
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
