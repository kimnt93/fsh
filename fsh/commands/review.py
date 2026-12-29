"""`fsh review …`: the questions that the data do not answer, and the decisions. The type `person`: whom does a text
mean? The type `contradiction`: two cards say the opposite; is one a mistake, or is each right under its own condition? The type `sample`: is this card right?

`decide` never runs in the helper process. A decision is the owner's only when it is typed in a terminal, as `fsh site on` checks it; no option, setting
or file takes the place of that (PPL-R2). A program can imitate a terminal; ADR-007 says what that means. About a person an agent proposes and the owner
decides; only somebody `new` to whom nobody is tied an agent settles alone (PPL-R4 to PPL-R6)."""

from __future__ import annotations

import sys
from typing import Any

from fsh.commands._call import PEOPLE, Call, Leaves
from fsh.core import contradictions, evidence, outside, persons
from fsh.core.db import has
from fsh.core.output import CliError, Result

FIELDS = ("id", "as", "person", "ground", "reason", "quote", "in", "record")
TYPES = ("person", "contradiction", "sample")
QUESTIONS = ("open", "owner", "settled")
STATES = (*contradictions.STATES, "any")


def list_(call: Call) -> Result:
    a = call.args
    if a.limit < 1 or a.after < 0:
        raise CliError("USAGE", "--limit starts at 1 and --after at 0")
    if a.type == "contradiction":
        if a.blind or a.by:
            raise CliError("USAGE", "--blind and --by belong to the type person")
        if a.person is not None:
            raise CliError("USAGE", "--person belongs to the type person; a contradiction is between two cards: --card")
        if a.status not in STATES:
            raise CliError("USAGE", f"a contradiction is {', '.join(contradictions.STATES)}; --status any shows all")
        return Result(contradictions.listed(call.conn(), None if a.status == "any" else a.status, a.limit, a.after, call.ctx.now, a.card))
    if a.type == "sample":
        return _samples(call)
    if a.card is not None:
        raise CliError("USAGE", "--card belongs to the type contradiction")
    if a.status not in QUESTIONS:
        raise CliError("USAGE", f"--status is {', '.join(QUESTIONS)} for the type person")
    if a.blind and a.status != "owner":
        raise CliError("USAGE", "--blind belongs to --status owner: the questions as the user sees them before they answer")
    if a.by and a.status != "settled":
        raise CliError("USAGE", "--by owner belongs to --status settled")
    if not outside.sees(call.ctx.caller):  # the words of a text and whom they may mean. How many wait for a session and for the owner is no word (LCK-R1)
        said = persons.review_list(call.conn(), a.status, 0, person=a.person)
        return Result({**said, "waiting": None} if a.person is not None else said,  # how many may mean this person could tell whether a guess at a name is right (LCK-R2)
                      [f"the questions are left out, because they hold words of texts, which are locked: {PEOPLE}"])
    return Result(persons.review_list(call.conn(), a.status, a.limit, a.after, a.person, bool(a.by), a.blind))


def _samples(call: Call) -> Result:
    """The cards that were drawn for the owner, always as they see them before they answer: neither who or what has made one nor what a session has said of it (SMP-R2)."""
    from fsh.core import drift
    a, conn = call.args, call.conn()
    if a.card is not None or a.person is not None or a.by or a.status not in ("open", "settled"):
        raise CliError("USAGE", "the type sample takes --status open or settled, --blind, --limit and --after")
    if not has(conn, "samples"):
        return Result({"waiting": 0, "reviews": [], "next": None}, ["this database is older than the samples of the cards: `fsh kb migrate` brings it up to date; it makes a backup first"])
    numbers, due = drift.for_owner(conn, a.status == "settled"), drift.next_sample(conn, call.ctx.now)
    out: dict[str, Any] = {"waiting": len(drift.for_owner(conn)), "reviews": [], "next": due and {k: due[k] for k in ("cards_missing", "day")}}
    if not outside.sees(call.ctx.caller):
        return Result(out, ["the cards are left out, because only the user judges them here: a locked session has a sample of its own, `fsh improve judge`"])
    return Result({**out, "reviews": [{**q, **(drift.owner_said(conn, n) if a.status == "settled" else {})} for n in numbers[a.after:a.after + a.limit] if (q := drift.shown(conn, n))]})


def _by_owner(call: Call, answers: list[dict[str, Any]]) -> bool:
    """True when a human has typed it. With `--by agent` an agent that works in a terminal says so."""
    if call.args.by == "agent" or not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    from fsh.commands.site import typed
    said = "\n".join(f"review {x['id']}: {x['as']} {x.get('person') or ''}".rstrip() for x in answers)
    typed(str(answers[0]["id"]), f"You decide as the owner:\n{said}\nThis holds until you take it back.")
    return True


def _answers(call: Call) -> list[dict[str, Any]]:
    a = call.args
    if (a.id is None) == (a.file is None):
        raise CliError("USAGE", "give the number of a review or --file")
    if a.id is not None:
        return [{"id": a.id, "as": a.said, "person": a.person, "ground": a.ground, "reason": a.reason, "quote": a.quote, "in": a.within, "record": call.json(a.record) if a.record else None}]
    items, _ = call.json_items(a.file)
    for i, x in enumerate(items):
        if not isinstance(x, dict) or type(x.get("id")) is not int or not isinstance(x.get("as"), str) or set(x) - set(FIELDS):
            raise CliError("VALIDATION_ERROR", f"answer {i} is malformed", details=[{"path": f"/{i}", "problem": f"an object with {', '.join(FIELDS)}; `id` is a number, `as` one of {', '.join(persons.ANSWERS)}"}])
    if not items:
        raise CliError("VALIDATION_ERROR", "the file holds no answer")
    return items


def _contradiction(call: Call) -> Result:
    a = call.args
    if a.id is None or a.file is not None:
        raise CliError("USAGE", "give the number of one contradiction")
    if a.said not in contradictions.STATES or any((a.person, a.ground, a.quote, a.within, a.record)):
        raise CliError("USAGE", f"--as is {', '.join(contradictions.STATES)} for a contradiction, with --reason, and for `explained` with --when-a and --when-b")
    owner = _by_owner(call, [{"id": a.id, "as": a.said}])
    run = None if owner and call.given_run() is None else call.run_id()
    return Result(contradictions.decide(call.conn(), a.id, a.said, a.reason or "", run, "owner" if owner else "agent", a.when_a, a.when_b))


def _cards(call: Call) -> Result:
    """Only the owner, in a terminal: a session judges the cards with tools of its own."""
    from fsh.core.user_cli import store_cards
    a = call.args
    if not a.answers or any(x is not None for x in (a.id, a.said, a.person, a.ground, a.reason, a.quote, a.within, a.record, a.file, a.when_a, a.when_b, a.by)) or a.run is not None:
        raise CliError("USAGE", "the type sample takes --answers and nothing else", "copy the whole command from the page Review of `fsh dashboard`")
    return Result(store_cards(a.answers))


def decide(call: Call) -> Result:
    if call.args.type == "sample":
        return _cards(call)
    if call.args.answers is not None:
        raise CliError("USAGE", "--answers belongs to the type sample", "answers about people: `fsh persons review --answers`")
    if call.args.type == "contradiction":
        return _contradiction(call)
    if call.args.said in contradictions.STATES or call.args.when_a or call.args.when_b:
        raise CliError("USAGE", f"--as is one of {', '.join(persons.ANSWERS)} for the type person")
    run, answers = call.given_run(), _answers(call)
    owner = _by_owner(call, answers)
    if not owner or run is not None:
        run = call.run_id()
    done, failed = [], []
    for x in answers:
        try:
            done.append(persons.decide(call.conn(), x["id"], x["as"] or "", x.get("reason") or "", x.get("quote") or "", person=x.get("person"), record=x.get("record"), within=x.get("in"),
                                       ground=x.get("ground"), by="owner" if owner else "agent", run_id=run))
        except CliError as e:
            if call.args.file is None:
                raise
            failed.append({"id": x["id"], "code": e.code, "message": e.message, "hint": e.hint})
    if call.args.file is None:
        return Result(done[0])
    if failed and not done:
        raise CliError(failed[0]["code"], f"none of {len(failed)} answers was stored: {failed[0]['message']}", failed[0]["hint"], details=failed)
    return Result({"decided": done, "failed": failed}, [f"{len(failed)} of {len(answers)} answers were not stored"] if failed else [])


def add(g: Leaves) -> None:
    p = g.leaf("list", list_, "the questions, best hints first; contradictions: the oldest first")
    p.add_argument("--type", choices=TYPES, default="person")
    p.add_argument("--status", choices=list(dict.fromkeys((*QUESTIONS, *STATES))), default="open",
                   help="person: open, owner (they wait for the user, with what an agent has proposed) or settled (with the decisions); contradiction: open, explained, withdrawn or any; sample: open or settled")
    p.add_argument("--person", help="person: only the questions that may mean this person; `waiting` counts these alone")
    p.add_argument("--blind", action="store_true", help="sample: always so; person, with --status owner: as `fsh persons review` asks them, in its order and without a word of an agent; what one has proposed stands apart, in `proposal`")
    p.add_argument("--by", choices=["owner"], help="person, with --status settled: only those that the user has answered, the last first")
    p.add_argument("--card", type=int, help="contradiction: only those of this card; `counts` counts these alone")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--after", type=int, default=0, help="skip this many")
    p = g.leaf("decide", decide, "answer a question. An agent's answer about a person is a proposal, but for somebody `new` whom nothing ties to a known one (skill fsh-people); the user decides, in a terminal")
    p.add_argument("id", type=int, nargs="?")
    p.add_argument("--type", choices=TYPES, default="person")
    p.add_argument("--as", dest="said", choices=(*persons.ANSWERS, *contradictions.STATES), help="contradiction (an agent decides, too): explained, withdrawn (it was none), or open again. person: same (with --person), not-same (the same, about one appearance or one link), new: somebody without a record, no-person: a company or a channel, owner: leave it to the owner, reopen: the owner takes a decision back")
    p.add_argument("--person")
    p.add_argument("--ground", choices=list(dict.fromkeys(g for words in evidence.GROUNDS.values() for g in words)), help="for an agent, but not with owner: what settles it, a word of `session/review.md` of the skill fsh-people")
    p.add_argument("--reason")
    p.add_argument("--quote", help="only without a terminal: word for word from the question or from a stored text")
    p.add_argument("--in", dest="within", help="the content id of the text with the quote, when the question does not show it")
    p.add_argument("--record", help="JSON of the new person (as for `person upsert`); without it the record is made from the mention")
    p.add_argument("--file", help="JSON: one answer or a list of {id, as, person?, ground?, reason, quote, in?, record?}")
    p.add_argument("--when-a", help="contradiction, explained: the condition under which card a is right; it is written on the card")
    p.add_argument("--when-b", help="the same for card b")
    p.add_argument("--answers", metavar="LIST", help="sample, only the user in a terminal: store what they have answered on the page Review of `fsh dashboard`, up to 20 answers at once; the page writes this command")
    p.add_argument("--by", choices=["agent"], help="for an agent that works in a terminal: the decision is not the owner's")
