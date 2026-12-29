"""`fsh skill …`: the skills that came with fsh, and which version of its pages a locked session follows (`fsh/core/versions.py`).

`activate` and `gate` are for the user alone, in a terminal, as `fsh site on` is: an agent that could choose the instructions of a session could unlock it (VER-R1),
and one that could start the gate could try until it fits."""

from __future__ import annotations

import sys
from contextlib import closing
from difflib import unified_diff
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core import config, versions
from fsh.core.db import Connection, connect, has, loads
from fsh.core.output import CliError, Result


def _conn() -> Connection | None:
    """None: there is no database yet, or one from before the versions."""
    if not config.db_path().exists():
        return None
    conn = connect()
    if has(conn, "skill_versions"):
        return conn
    conn.close()
    return None


def _must() -> Connection:
    if (conn := _conn()) is None:
        raise CliError("NOT_FOUND", "there is no database with versions yet", "`fsh kb init` makes one, `fsh kb migrate` brings an older one up to date")
    return conn


def described() -> list[dict[str, str]]:
    """Name and description of each skill, as its SKILL.md says them."""
    import yaml
    out = []
    for path in sorted((config.repo_root() / "skills").glob("*/SKILL.md")):
        head = yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])
        out.append({"name": head["name"], "description": head["description"]})
    return out


def list_(args: Any) -> Result:
    rows, conn = described(), _conn()
    if conn is None:
        return Result({"skills": rows}, ["there is no database with versions yet: `fsh kb init` or `fsh kb migrate`"])
    try:
        known = {r.pop("skill"): r for r in versions.listed(conn)}
    finally:
        conn.close()
    return Result({"skills": [{**r, **known.get(r["name"], {})} for r in rows]}, [w for name, r in known.items() if r["waits"] for w in versions.Follows(name, r["active"] or "none", {}, r["waits"]).warnings])


def show(args: Any) -> Result:
    conn = _must()
    try:
        out = versions.shown(conn, args.skill)
        if args.version:
            row = conn.execute("SELECT pages_json FROM skill_versions WHERE skill = ? AND version = ?", (args.skill, args.version)).fetchone()
            if row is None:
                raise CliError("NOT_FOUND", f"{args.skill} has no such version", f"`fsh skill show {args.skill}` lists them")
            return Result({"skill": args.skill, "version": args.version, "pages": loads(row[0], {})})
        return Result(out)
    finally:
        conn.close()


def _changes(conn: Connection, skill: str, old: str | None, new: str) -> str:
    """What the user reads before they type the name: for each page how many lines come and go."""
    pages = {v: loads(r[0], {}) for v in (old, new) if (r := conn.execute("SELECT pages_json FROM skill_versions WHERE skill = ? AND version = ?", (skill, v)).fetchone())}
    before, after, out = pages.get(old, {}), pages.get(new, {}), []
    for name in sorted({*before, *after}):
        lines = [x for x in unified_diff(before.get(name, "").splitlines(), after.get(name, "").splitlines(), lineterm="") if x[:1] in "+-" and x[:3] not in ("+++", "---")]
        if lines:
            out.append(f"  {name}: {sum(x[0] == '+' for x in lines)} lines come, {sum(x[0] == '-' for x in lines)} go")
    return "\n".join(out) or "  its pages say the same"


def activate(args: Any) -> Result:
    from fsh.commands.site import person_only, typed
    person_only()
    conn = _must()
    try:
        now = versions.shown(conn, args.skill)
        wanted, seen = args.version or now["on_disk"], now["active"]
        found = next((v for v in now["versions"] if v["version"] == wanted), None)
        if found is None:
            raise CliError("NOT_FOUND", f"{args.skill} has no such version", f"`fsh skill show {args.skill}` lists them")
        if wanted == seen:
            return Result({**found, "changed": False})
        typed(args.skill, f"The sessions of {args.skill} follow version {seen or 'none'}. From the next one on they follow {wanted}, which is {found['state']} now:\n{_changes(conn, args.skill, seen, wanted)}\n"
                          f"`fsh skill show {args.skill} --version {wanted}` shows its pages.")
        return Result(versions.move(conn, args.skill, wanted, "active", "the user has activated it", "owner", seen=seen))
    finally:
        conn.close()


def _ask_key(m: Any) -> dict[str, Any]:
    """The owner says once what would have been right in place of this card. Its words come from a text, so nothing in them may move the cursor."""
    from fsh.core import mistakes
    from fsh.core.user_cli import _show
    card, segment = m.wrong, m.given["segment"]
    said, quote = " ".join(s["text"] for s in m.given["content"]["segments"] if s["seq"] >= segment), card["citation"]["quote"]
    whole = " ".join(s["text"] for s in m.given["content"]["segments"])
    at = max(whole.find(quote), 0) if quote in whole else whole.find(said)
    _show(f"\n--- card {m.number}, which you have marked wrong: {m.cause} ---")
    for name in ("subject", "claim", "conditions", "numbers", "invalidation"):
        if card.get(name):
            _show(f"  {name}: {card[name]}")
    _show(f"  speaker: {(card['citation'].get('speaker') or {}).get('person_id') or 'nobody'}")
    _show(f"  quote:   {quote}")
    _show(f"  around:  {whole[max(0, at - mistakes.AROUND):at + len(quote) + mistakes.AROUND]}")
    _show(f"  known to appear: {', '.join(sorted(mistakes.shown_people(m.given))) or 'nobody'}")
    print("\nWhat would have been right? A session repairs the mistake when it does this at the same place of the text:\n"
          "  none                        it makes no card there\n  speaker <person id>         it names this person; `speaker nobody` for none\n"
          "  with <words> without <words>   a card holds all the first words and none the second ones; either part may be left out.\n"
          "                              Between entries a comma, between words that are equally good `|`: with 10 days|ten days, volume without stop")
    while True:
        try:
            typed_ = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            raise CliError("USAGE", "no key was given: nothing was started") from None
        try:
            return mistakes.key_for(m, _key_from(typed_))
        except CliError as e:
            _show(f"{e.message}. {e.hint or ''}")


def _key_from(text: str) -> dict[str, Any]:
    word, _, rest = text.partition(" ")
    if text == "none":
        return {"no_card": True}
    if word == "speaker" and rest.strip():
        return {"speaker": None if rest.strip() == "nobody" else rest.strip()}
    if word in ("with", "without"):
        first, _, second = rest.partition(" without ") if word == "with" else ("", "", rest)
        return {"with": first.split(",") if first else [], "without": second.split(",") if second else []}
    raise CliError("USAGE", "this is none of the four")


def gate(args: Any) -> Result:
    """Only the user starts it, and an agent gets the command to show: nothing is read before that is asked."""
    from fsh.commands.site import person_only, typed
    command = " ".join(["fsh skill gate", args.skill, *(["--mistake", str(args.mistake)] if args.mistake is not None else []), *(["--first"] if args.first else [])])
    try:
        person_only()
    except CliError as e:
        raise CliError(e.code, "only the user starts the gate, in a terminal, and types the name", f"show the user this command, for a terminal of their own: `{command}`") from None
    from fsh.agent import loop, trial
    from fsh.core import gate as gates, mistakes
    if args.skill not in gates.SKILLS:
        raise CliError("NOT_FOUND", "this skill has no gate", f"one of {', '.join(gates.SKILLS)}")
    if args.first and args.mistake is not None:
        raise CliError("USAGE", "a version that has none before it repairs no mistake", "leave --mistake out")

    def store() -> Any:
        return closing(_must())
    if args.mistake is None and not args.first:
        with store() as conn:
            mistakes.must_have(conn)
            found = [{"number": m.number, "cause": m.cause, "marked": m.at, "tried_by": mistakes.tried_by(conn, args.skill, m.number)} for m in mistakes.there_are(conn, args.skill)]
        return Result({"skill": args.skill, "mistakes": found}, [] if found else [NONE_YET[args.skill]])
    with store() as conn:
        mistakes.must_have(conn)
        if args.mistake is not None and not mistakes.there_are(conn, args.skill):
            raise CliError("NOT_FOUND", NONE_YET[args.skill])
    with trial.Sessions(loop.chosen()) as sessions:
        if args.first:
            return Result(gates.first(store, args.skill, sessions, typed=lambda text: typed(args.skill, text)))
        return Result(gates.run(store, args.skill, args.mistake, sessions, key=_ask_key, typed=lambda text: typed(args.skill, text)))


NONE_YET = {"fsh-cards": "no card is marked wrong yet, so there is no mistake to repair: no session was started and no use of the hidden cases is counted",
            "fsh-people": "you have corrected no answer of an agent about a person yet, so there is no mistake to repair: no session was started and no use of the hidden cases is counted"}


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh skill", description="The skills that came with fsh, and the version of its pages that a locked session follows. A person's rulebook is `fsh rulebook`.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    ls = sub.add_parser("list", help="the skills; for those whose pages a session follows also the active version, and the one that waits")
    s = sub.add_parser("show", help="the versions of one skill")
    s.add_argument("skill", help=f"one of {', '.join(versions.PAGES)}")
    s.add_argument("--version", help="the pages of this version")
    a = sub.add_parser("activate", help="only you, in a terminal: the version that the sessions follow from now on")
    a.add_argument("skill")
    a.add_argument("version", nargs="?", help="without it the one that came with this fsh")
    g = sub.add_parser("gate", help="only you, in a terminal: whether the changed pages on this computer repair a mistake and are not worse than the version in use")
    g.add_argument("skill")
    g.add_argument("--mistake", type=int, help="the number of a mistake; without it the mistakes that can be named are listed, and nothing is started")
    g.add_argument("--first", action="store_true", help="a version that has none before it: the open cases alone, against the marks of the spec")
    for q in (ls, s, a, g):
        q.add_argument("--format", choices=["json", "text"], default="json")
    _run("skill", p, list(sys.argv[1:] if argv is None else argv), lambda args: {"list": list_, "show": show, "activate": activate, "gate": gate}[args.cmd](args))
