"""The gate of a changed skill: the changed pages of `fsh-cards` or `fsh-people` count only when they repair a mistake that the owner has marked, do not get
worse on the open cases, and are not worse on the hidden ones (specs/06-explore-improve-eval.md §2.4). It stops at the first part that fails.

    the mistake (9 runs each) ─► the open cases ─► one use of the hidden cases ─► the record `evals/gates/<skill>-<version>.json`

Of the hidden cases only totals leave their folder (CAS-R1): they stand in `FSH_SEALED_DIR/<skill>/`, and beside them `uses.json`, which counts. This file starts no
session: whoever calls it hands in what plays one (`fsh/agent/trial.py`)."""

from __future__ import annotations

import fcntl
import json
import logging
import os
import random
import re
import secrets
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterable, Iterator, Mapping, NamedTuple, Protocol, Sequence, TypeVar

from fsh.core import config, eval_cli, evidence, mistakes, runs, sites, versions
from fsh.core.db import Connection
from fsh.core.ids import utc_now
from fsh.core.output import CliError

SKILLS = ("fsh-cards", "fsh-people")
MOST_USES = 10  # of one version of the hidden cases
SMALLEST = 60  # hidden cases of a skill
RUNS, SELDOM, MOSTLY = 9, 2, 7  # of a mistake: runs of each version; the active one repairs it in at most, the changed one in at least so many
NAMES = 3  # mistakes for one changed version
TOGETHER = 15  # questions about people in one session, as in real use
T = TypeVar("T")


class Told(CliError):
    """An error that holds nothing of a case or a mistake."""


# --- the rules, in whole numbers --------------------------------------------------------------------------

def none_falls(cases: int, old: Sequence[int], new: Sequence[int]) -> bool:
    """GAT-R2: over all runs of the open cases the changed version solves at most 2.0 points less."""
    return 100 * (sum(old) - sum(new)) <= 2 * cases * len(old)


def not_worse(cases: int, wins: int, losses: int) -> bool:
    """GAT-R6. A loss is a case that only the active version solves, a win one that only the changed one solves; every use of the two versions is in the sums."""
    return 100 * (losses - wins) <= cases


def no_slide(cases: int, uses: int, first: int, solved: int) -> bool:
    """GAT-R7: against what the active version solved in the first use of these cases that ended."""
    return 50 * (uses * first - solved) <= cases


def repairs(old: int, new: int) -> bool:
    """GAT-R8, of 9 runs each that came to their end."""
    return old <= SELDOM and new >= MOSTLY


ENDED = ("done", "calls", "time")


def came_to_its_end(why: str) -> bool:
    """Of a session: it said `done`, also without a card, or its calls or its time were used up. Any other one broke off, says nothing, and is started again."""
    return why in ENDED


class Try(NamedTuple):
    """One mistake that one changed version has been given: runs that came to their end, and how many of them repaired it."""

    token: str
    old: tuple[int, int] = (0, 0)
    new: tuple[int, int] = (0, 0)

    @property
    def seldom(self) -> bool:
        """The active version repairs it by itself too often: it is no steady mistake."""
        return self.old[1] > SELDOM

    @property
    def repaired(self) -> bool | None:
        """None: there are runs to come."""
        if self.seldom:
            return False
        return None if self.old[0] < RUNS or self.new[0] < RUNS else repairs(self.old[1], self.new[1])


def may_run(tries: Sequence[Try], token: str | None) -> str | None:
    """GAT-R10: why this mistake is not run for this version, or None. `tries` in the order in which they were named; `token` None: it was never named for it."""
    for t in tries:
        if t.token == token:
            return "it was run for this version already, and each mistake is run once" if t.repaired is False else None
    if len(tries) >= NAMES:
        return f"{NAMES} mistakes were named for this version, and more are not run"
    if tries and not tries[-1].seldom:
        return "another mistake was named for this version, and the next one is run only when the active version has repaired the last one 3 times or more"
    return None


# --- the hidden cases (contract C17) ----------------------------------------------------------------------

class CardCase(NamedTuple):
    text: dict[str, Any]
    cards: list[dict[str, Any]]
    extras: int


class Sealed(NamedTuple):
    """One version of the hidden cases of a skill. `sum`: a checksum over every file with its name."""

    skill: str
    sum: str
    cases: list[Any]


class _Faults:
    """What is out of order, by its place and never by its words (CAS-R1)."""

    def __init__(self) -> None:
        self.found: list[dict[str, str]] = []

    def add(self, place: str, problem: str) -> None:
        self.found.append({"path": place, "problem": problem})

    def text(self, value: Any, place: str, empty: bool = False) -> bool:
        good = isinstance(value, str) and (empty or bool(value.strip()))
        if not good:
            self.add(place, "a text has to stand here")
        return good

    def one_of(self, value: Any, allowed: Iterable[Any], place: str, what: str) -> bool:
        good = isinstance(value, (str, int, type(None))) and not isinstance(value, bool) and value in allowed
        if not good:
            self.add(place, f"this is no {what}")
        return good

    def shape(self, value: Any, kind: type, place: str) -> bool:
        good = isinstance(value, kind) and not (kind is int and isinstance(value, bool))
        if not good:
            self.add(place, f"this is no {({dict: 'object', list: 'list', int: 'whole number'})[kind]}")
        return good

    def fields(self, value: Any, place: str, needs: Iterable[str], may: Iterable[str] = ()) -> bool:
        """An object with these fields. An unknown one is not named: a mistyped name could change what a case asks."""
        if not self.shape(value, dict, place):
            return False
        lacks = [n for n in needs if n not in value]
        for n in lacks:
            self.add(f"{place}/{n}", "it is missing")
        if not value.keys() <= {*needs, *may}:
            self.add(place, "it holds a field that the form does not know")
        return not lacks


def folder(home: Path | None = None) -> Path:
    """`FSH_SEALED_DIR`, when it keeps a secret: outside every checkout and the home folder of fsh, and for its owner alone."""
    given = os.environ.get("FSH_SEALED_DIR") or ""
    if not given:
        raise CliError("USAGE", "FSH_SEALED_DIR is not set: fsh does not know where the hidden cases are", "set it to their folder for this command")
    at = Path(given).expanduser()
    why = sites.unsafe_place(at, home or config.data_dir())
    if why is None:
        try:
            why = sites.unsafe_folder(os.lstat(at), os.geteuid())
        except OSError:
            why = "there is no such folder"
    if why:
        raise CliError("UNSUPPORTED", f"the folder in FSH_SEALED_DIR does not keep the hidden cases: {why}", "correct this by hand; fsh changes nothing there")
    return at.resolve()


def _files(at: Path) -> dict[str, bytes]:
    """Every file below, by its name: read once, so that what is measured is what the checksum says."""
    out = {}
    for p in sorted(at.rglob("*")):
        if p.is_symlink() or not p.is_dir() and not p.is_file():
            raise CliError("VALIDATION_ERROR", "among the hidden cases is a link, or something that is no file", "put the files themselves there: nothing was started")
        if p.is_file():
            out[p.relative_to(at).as_posix()] = p.read_bytes()
    return out


def checksum(files: Mapping[str, bytes]) -> str:
    """Whatever order the disk lists them in."""
    h = sha256()
    for name in sorted(files):
        h.update(f"{len(name.encode())}:{len(files[name])}:".encode() + name.encode() + files[name])
    return h.hexdigest()


def _json(data: bytes | None, place: str, bad: _Faults) -> Any:
    if data is None:
        bad.add(place, "the file is missing")
        return None
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        bad.add(place, "this is no JSON")
        return None


def sealed(skill: str, at: Path) -> Sealed:
    """The hidden cases of a skill, all in order and at least 60, or a refusal: then nothing runs."""
    if not (at / skill).is_dir() or (at / skill).is_symlink():
        raise CliError("NOT_FOUND", f"there are no hidden cases for {skill}", f"they stand in FSH_SEALED_DIR/{skill}")
    files, bad = _files(at / skill), _Faults()
    cases = _people(files, bad) if skill == "fsh-people" else _cards(files, bad)
    if not bad.found and len(cases) < SMALLEST:
        bad.add("/", f"these are {len(cases)} cases, and a gate needs {SMALLEST}")
    if bad.found:
        raise _out_of_order(bad)
    return Sealed(skill, checksum(files), cases)


def _out_of_order(bad: _Faults) -> CliError:
    return CliError("VALIDATION_ERROR", f"{len(bad.found)} things in the hidden cases are out of order: nothing was started and no use is counted", "each stands here with its place; a case is told by its number in the order of the names, from 1", details=bad.found[:50])


def _people(files: Mapping[str, bytes], bad: _Faults) -> list[eval_cli.Case]:
    """`cases.json` in the form of `evals/people/set_c.json`."""
    data, out = _json(files.get("cases.json"), "/cases.json", bad), []
    if data is None or not bad.fields(data, "/", ("people", "mentions"), ("note",)) or not bad.shape(data["people"], list, "/people") or not bad.shape(data["mentions"], list, "/mentions"):
        return []
    people = []
    for i, p in enumerate(data["people"]):
        place = f"/people/{i}"
        if not bad.fields(p, place, ("id", "names"), ("accounts", "pages", "registry", "employer", "topics", "beside", "note", "why")):
            continue
        try:
            if not isinstance(p["names"], list):
                raise TypeError
            beside = [evidence.beside_key(str(b).removeprefix("with ")) for b in p.get("beside") or []]
            people.append(evidence.person({**p, "beside": beside}))
            if not isinstance(p["id"], str) or not p["id"] or not people[-1].names or any(not isinstance(n, str) for n in p["names"]):
                bad.add(place, "a person has an id and a name")
        except Exception:  # noqa: BLE001 - the words of an error could be those of the case
            bad.add(place, "this is not the form of a person")
    ids = [p.id for p in people]
    if len(set(ids)) != len(ids):
        bad.add("/people", "two people have the same id")
    seen: set[str] = set()
    for i, m in enumerate(data["mentions"]):
        place = f"/mentions/{i}"
        if not bad.fields(m, place, ("id", "mention", "person"), ("group", "settled", "misleads", "why", "text", "proof", "alone", "note")) or not bad.text(m["id"], f"{place}/id"):
            continue
        if m["id"] in seen:
            bad.add(f"{place}/id", "another mention has the same id")
        seen.add(m["id"])
        if m.get("settled") not in (None, True, False):
            bad.add(f"{place}/settled", "it is true or false")
        if not bad.one_of(m["person"], (None, *ids), f"{place}/person", "person of this file"):
            continue
        text = m.get("text") or {}
        if not bad.shape(text, dict, f"{place}/text"):
            continue
        if not text.keys() <= {"title", "around", "topics", "others"} or any(not isinstance(v, (str, list)) or isinstance(v, list) and any(not isinstance(x, str) for x in v) for v in text.values()):
            bad.add(f"{place}/text", "it holds a title, the words around the name, topics and others")
            continue
        case = _person_case(m, people, text, place, bad)
        if case:
            out.append(case)
    return out


def _person_case(m: Mapping[str, Any], people: list[evidence.Person], text: dict[str, Any], place: str, bad: _Faults) -> eval_cli.Case | None:
    try:
        said = evidence.mention(**m["mention"])
        if said.get("role") not in evidence.ROLES or not (said.get("name") or said.get("handle") or said.get("account_id")):
            bad.add(f"{place}/mention", "a mention has a role, and a name or an account")
            return None
        others = [text["others"]] if isinstance(text.get("others"), str) else text.get("others", [])
        topics = [text["topics"]] if isinstance(text.get("topics"), str) else text.get("topics", [])
        truth = m["person"] or (eval_cli.NOBODY if m.get("group") == "company_or_channel" else eval_cli.SOMEBODY_NEW)
        case = eval_cli.Case(m["id"], dict(m["mention"]), people, truth, frozenset(evidence.beside_key(o) for o in others), tuple(topics), text, str(m.get("group") or ""), m.get("settled"))
        verdict = eval_cli.judged([case])[0]
    except Exception:  # noqa: BLE001 - as above
        bad.add(f"{place}/mention", "this is not the form of a mention")
        return None
    if verdict.status != "review":
        bad.add(place, "fsh settles this one by itself: it never becomes a question")
    elif case.settled is not False and truth not in (eval_cli.NOBODY, eval_cli.SOMEBODY_NEW, *(c.id for c in verdict.candidates)):
        bad.add(f"{place}/person", "the question does not name this person: nobody could solve it")
    return case


def _cards(files: Mapping[str, bytes], bad: _Faults) -> list[CardCase]:
    """A folder for each case, with `input.json` and `expected.json` in the form of `evals/transform` and the fields that C17 adds."""
    out = []
    for i, name in enumerate(sorted({n.split("/")[0] for n in files if "/" in n}), 1):
        place = f"/case {i}"
        given, key = (_json(files.get(f"{name}/{n}.json"), f"{place}/{n}.json", bad) for n in ("input", "expected"))
        if given is None or key is None:
            continue
        before = len(bad.found)
        text = _card_text(given, f"{place}/input.json", bad)
        cards = _card_key(key, given if text else {}, text, f"{place}/expected.json", bad)
        if len(bad.found) == before and text:
            out.append(CardCase(text, cards, key.get("extras") or 0))
    return out


def _card_text(given: Any, place: str, bad: _Faults) -> dict[str, Any] | None:
    if not bad.fields(given, place, ("content_id", "chunk_view"), ("platform", "cast", "note", "stored", "why")) or not bad.text(given["content_id"], f"{place}/content_id") or not bad.text(given["chunk_view"], f"{place}/chunk_view"):
        return None
    cast, stored, good = given.get("cast") or [], given.get("stored") or [], True
    if not bad.shape(cast, list, f"{place}/cast") or not bad.shape(stored, list, f"{place}/stored"):
        return None
    for i, p in enumerate(cast):
        good &= bad.fields(p, f"{place}/cast/{i}", (), ("person_id", "role", "name", "handle", "note")) and all(p.get(k) is None or bad.text(p[k], f"{place}/cast/{i}/{k}") for k in ("person_id", "role", "name", "handle"))
    form = _card_form()
    for i, c in enumerate(stored):
        at = f"{place}/stored/{i}"
        if not bad.fields(c, at, ("id", "kind", "domain", "category", "subject", "claim", "terms", "evidence_level"), (*form, "status", "note")) or not bad.shape(c["id"], int, f"{at}/id"):
            good = False
            continue
        from jsonschema import Draft202012Validator
        for name, how in form.items():
            if name in c and name != "citation" and next(Draft202012Validator(how).iter_errors(c[name]), None):
                bad.add(f"{at}/{name}", "this is not the form of a card")
                good = False
    ids = [c.get("id") for c in stored if isinstance(c, dict)]
    if len({str(i) for i in ids}) != len(ids):
        bad.add(f"{place}/stored", "two cards have the same id")
        good = False
    if not good:
        return None
    text = eval_cli.text_of(given)
    segments = text["content"]["segments"]
    if not segments or [s["seq"] for s in segments] != list(range(len(segments))) or any(not s["text"].strip() for s in segments):
        bad.add(f"{place}/chunk_view", "its segments are numbered from 0 on, and each holds a text")
        return None
    return text


def _card_form() -> dict[str, Any]:
    from fsh.core import records
    return dict(records.load_schema("card")["properties"])


DECISIONS = ("same", "refines", "related", "contradicts", "new", "disputes")


def _card_key(key: Any, given: Mapping[str, Any], text: Mapping[str, Any] | None, place: str, bad: _Faults) -> list[dict[str, Any]]:
    if not bad.fields(key, place, ("cards",), ("extras", "note", "why")) or not bad.shape(key["cards"], list, f"{place}/cards"):
        return []
    if key.get("extras") is not None and bad.shape(key["extras"], int, f"{place}/extras") and key["extras"] < 0:
        bad.add(f"{place}/extras", "it is 0 or more")
    form, out = _card_form(), []
    stored = {c["id"] for c in given.get("stored") or []}
    people = (mistakes.shown_people(text) | {s.get("speaker_hint") or (s.get("author") or {}).get("handle") for s in text["content"]["segments"]} | {p.get("handle") for p in given.get("cast") or []}) - {None} if text else set()
    for i, c in enumerate(key["cards"]):
        at = f"{place}/cards/{i}"
        if not bad.fields(c, at, ("kind", "category"), ("action", "terms", "segment_seq", "decision", "target", "speaker", "note", "why")):
            continue
        for name in ("kind", "category", "action"):
            if name in c:
                for value in c[name] if isinstance(c[name], list) else [c[name]]:
                    bad.one_of(value, (*form[name]["enum"], *([None] if name == "action" else [])), f"{at}/{name}", name)
        if "decision" in c:
            for value in c["decision"] if isinstance(c["decision"], list) else [c["decision"]]:
                bad.one_of(value, DECISIONS, f"{at}/decision", "decision")
            if c["decision"] == []:
                bad.add(f"{at}/decision", "no decision would be right")
        if not isinstance(c.get("terms", []), list) or any(not isinstance(t, str) for t in c.get("terms", [])):
            bad.add(f"{at}/terms", "this is no list of terms")
        if c.get("segment_seq") is not None and text:
            bad.one_of(c["segment_seq"], range(len(text["content"]["segments"])), f"{at}/segment_seq", "segment of the text")
        if c.get("target") is not None and text:
            bad.one_of(c["target"], stored, f"{at}/target", "card that the store holds before")
        if c.get("speaker") is not None and text:
            bad.one_of(c["speaker"], people, f"{at}/speaker", "speaker whom the text shows")
        out.append({k: v for k, v in c.items() if v is not None or k in ("speaker", "action")})
    return out


# --- is a case solved? ------------------------------------------------------------------------------------

class Made(NamedTuple):
    """A card that a session has stored: as it was handed in, with its decision. `targets`: the card that it joined, or those to which it is linked by that decision."""

    card: Mapping[str, Any]
    decision: str
    targets: frozenset[int] = frozenset()
    valid: bool = True


class Did(NamedTuple):
    """One session. `why`: how it ended (`fsh.agent.launch.Ended`). `answers`: by the number of the question, `person` being the `who` of the candidate."""

    why: str
    made: Sequence[Made] = ()
    answers: Mapping[int, Mapping[str, Any]] = {}


def _is(expected: Mapping[str, Any], m: Made) -> bool:
    if "decision" in expected and m.decision not in (expected["decision"] if isinstance(expected["decision"], list) else [expected["decision"]]):
        return False
    if "target" in expected and expected["target"] not in m.targets:
        return False
    if "speaker" in expected:
        said, who = m.card["citation"].get("speaker") or {}, expected["speaker"]
        named = said.get("person_id") or (str(said.get("handle") or "").lstrip("@") if who is not None else None)
        if named != (who if who is None else who.lstrip("@")):
            return False
    return eval_cli.card_matches(dict(expected), dict(m.card))


def solves_cards(cards: Sequence[Mapping[str, Any]], extras: int, made: Sequence[Made]) -> bool:
    """Every expected card is there, each by another one that came, all are valid, and no more than `extras` others came. In whatever order they stand."""
    if any(not m.valid for m in made) or len(made) - len(cards) > extras or len(made) < len(cards):
        return False
    takes: dict[int, int] = {}  # which expected card one that came stands for

    def place(e: int, tried: set[int]) -> bool:
        for i, m in enumerate(made):
            if i not in tried and _is(cards[e], m):
                tried.add(i)
                if i not in takes or place(takes[i], tried):
                    takes[i] = e
                    return True
        return False
    return all(place(e, set()) for e in range(len(cards)))


def solves_person(case: eval_cli.Case, answer: Mapping[str, Any] | None) -> bool:
    """The answer is that of the key, `owner` included. A question without an answer is not solved."""
    if answer is None:
        return False
    return eval_cli._right(case, None if answer["as"] == "owner" else answer["person"] if answer["as"] == "same" else str(answer["as"]))


# --- uses.json: the only thing that stops the 11th use ----------------------------------------------------

class Pair(NamedTuple):
    """What is compared, and with what."""

    skill: str
    old: str
    new: str
    program: str
    model: str


class Sums(NamedTuple):
    """All uses of two versions that have ended, added up."""

    uses: list[int]
    cases: int
    wins: int
    losses: int
    first: int
    old: int
    new: int
    valid: bool

    @property
    def passed(self) -> bool:
        return self.valid and not_worse(self.cases, self.wins, self.losses) and no_slide(self.cases, len(self.uses), self.first, self.new)


_USE = {"skill": str, "set": str, "number": int, "old": str, "new": str, "program": str, "model": str, "at": str, "open": dict, "by": str, "state": str}
_TOTALS = {"cases": int, "wins": int, "losses": int, "solved_old": int, "solved_new": int, "valid": bool, "ended": int}
_RUNNING = {"seed": str, "cases": int, "valid": bool, "did_old": str, "did_new": str}
_TRY = {"skill": str, "new": str, "old": str, "program": str, "model": str, "token": str, "by": str, "old_runs": list, "new_runs": list}


def _has(row: Any, form: Mapping[str, type]) -> bool:
    return isinstance(row, dict) and row.keys() == form.keys() and all(type(row[k]) is t for k, t in form.items())


def _sound(d: Any) -> bool:
    """Whether `uses.json` is what fsh has written. Anything else counts as damaged and never as "no uses"."""
    if not isinstance(d, dict) or d.keys() != {"form", "uses", "mistakes"} or d["form"] != 1 or not isinstance(d["uses"], list) or not isinstance(d["mistakes"], list):
        return False
    numbers: dict[tuple[str, str], int] = {}
    for u in d["uses"]:
        ended = isinstance(u, dict) and u.get("state") == "ended"
        if not _has(u, {**_USE, **(_TOTALS if ended else _RUNNING)}) or u["state"] not in ("ended", "running") or u["cases"] < 1 or u["open"].keys() != {"cases", "old", "new"}:
            return False
        if u["number"] != numbers.get((u["skill"], u["set"]), 0) + 1:  # one that was taken out
            return False
        numbers[u["skill"], u["set"]] = u["number"]
        if ended and not (0 <= u["wins"] <= u["solved_new"] <= u["cases"] and 0 <= u["losses"] <= u["solved_old"] <= u["cases"] and u["solved_new"] - u["solved_old"] == u["wins"] - u["losses"]):
            return False
        if not ended and any(len(u[k]) != u["cases"] or set(u[k]) - set(".01") for k in ("did_old", "did_new")):
            return False
    return all(_has(t, _TRY) and all(len(r) == 2 and all(type(n) is int for n in r) and 0 <= r[1] <= r[0] <= RUNS for r in (t["old_runs"], t["new_runs"])) for t in d["mistakes"])


class Uses:
    """`uses.json` and its lock. The lock is held for moments only; a gate that lives holds a file of its own as long, and the system lets go of it when the gate
    ends, however it ends. So another gate knows a use that is running from one that broke off."""

    def __init__(self, at: Path) -> None:
        self.at, self.me = at, secrets.token_hex(8)
        self._life: int | None = None

    def __enter__(self) -> Uses:
        with self._turn():  # so no other gate takes this file for one without a holder
            try:
                self._life = os.open(self._of(self.me), os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            except OSError as e:
                raise Told("UNSUPPORTED", f"the folder in FSH_SEALED_DIR cannot be written: {os.strerror(e.errno or 0)}", "a use has to be counted before the first hidden case is run") from None
            fcntl.flock(self._life, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return self

    def __exit__(self, *a: object) -> None:
        self._of(self.me).unlink(missing_ok=True)
        if self._life is not None:
            os.close(self._life)

    def _of(self, who: str) -> Path:
        return self.at / f"gate-{who}.lock"

    def _lives(self, who: str) -> bool:
        if who == self.me:
            return True
        try:
            fd = os.open(self._of(who), os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._of(who).unlink(missing_ok=True)
            return False
        except BlockingIOError:
            return True
        finally:
            os.close(fd)

    @contextmanager
    def _turn(self) -> Iterator[int]:
        try:
            lock = os.open(self.at / "uses.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        except OSError as e:
            raise Told("UNSUPPORTED", f"the lock beside the hidden cases cannot be opened: {os.strerror(e.errno or 0)}", "correct this by hand; nothing was started") from None
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield lock
        finally:
            os.close(lock)

    def _read(self, lock: int) -> dict[str, Any]:
        """The lock says how much stood in the file last: one that is gone or holds less has lost uses."""
        noted = os.pread(lock, 20, 0).strip() or b"0"
        most = int(noted) if noted.isdigit() else 1 << 30
        try:
            fd = os.open(self.at / "uses.json", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        except FileNotFoundError:
            d: Any = {"form": 1, "uses": [], "mistakes": []}
        except OSError:
            d = None
        else:
            with open(fd, encoding="utf-8") as f:
                try:
                    d = json.load(f)
                except (ValueError, RecursionError):
                    d = None
        if not _sound(d) or len(d["uses"]) + len(d["mistakes"]) < most:
            raise Told("CONFLICT", "uses.json beside the hidden cases is damaged, or uses are missing in it: nobody knows how often they were used", "put back the last good copy of it; fsh starts nothing before that")
        return d

    def _write(self, lock: int, d: dict[str, Any]) -> None:
        """Whole, or not at all."""
        assert _sound(d)
        part = self.at / "uses.json.part"
        try:
            part.unlink(missing_ok=True)
            with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600), "w", encoding="utf-8") as f:
                f.write(json.dumps(d, indent=1) + "\n")
                f.flush()
                os.fsync(f.fileno())
            part.replace(self.at / "uses.json")
            fd = os.open(self.at, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            os.pwrite(lock, b"%-20d" % (len(d["uses"]) + len(d["mistakes"])), 0)
            os.fsync(lock)
        except OSError as e:
            raise Told("UNSUPPORTED", f"uses.json beside the hidden cases cannot be written: {os.strerror(e.errno or 0)}", "make room or give the folder back its rights; nothing more was started") from None

    def _change(self, how: Callable[[dict[str, Any]], T]) -> T:
        with self._turn() as lock:
            d = self._read(lock)
            before = json.dumps(d)
            out = how(d)
            if json.dumps(d) != before:
                self._write(lock, d)
            return out

    def _look(self, how: Callable[[dict[str, Any]], T]) -> T:
        with self._turn() as lock:
            return how(self._read(lock))

    # --- the mistakes that one changed version was given (GAT-R10)

    def tries(self, p: Pair) -> list[Try]:
        return self._look(lambda d: self._tries(d, p))

    def _tries(self, d: Mapping[str, Any], p: Pair) -> list[Try]:
        return [Try(t["token"], tuple(t["old_runs"]), tuple(t["new_runs"])) for t in d["mistakes"] if (t["skill"], t["new"]) == (p.skill, p.new)]

    def name(self, p: Pair, token: str) -> Try:
        """The mistake counts for this version from now on, before its first run."""
        def how(d: dict[str, Any]) -> Try:
            tries = self._tries(d, p)
            if why := may_run(tries, token):
                raise Told("CONFLICT", f"this mistake is not run: {why}", "change the page once more: another version may name mistakes again")
            row = next((t for t in d["mistakes"] if t["token"] == token), None)
            if row is None:
                d["mistakes"].append({"skill": p.skill, "new": p.new, "old": p.old, "program": p.program, "model": p.model, "token": token, "by": self.me, "old_runs": [0, 0], "new_runs": [0, 0]})
                return Try(token)
            t = next(t for t in tries if t.token == token)
            if (row["old"], row["program"], row["model"]) != (p.old, p.program, p.model):
                raise Told("CONFLICT", "this mistake was begun with another active version, program or model, and each mistake is run once", "choose that program and model again, or change the page once more")
            if t.repaired is None:
                if row["by"] != self.me and self._lives(row["by"]):
                    raise Told("CONFLICT", "another gate runs this mistake just now", "wait for it")
                row["by"] = self.me
            return t
        return self._change(how)

    def ran(self, token: str, changed: bool, good: bool) -> Try:
        """One more run that came to its end."""
        def how(d: dict[str, Any]) -> Try:
            row = next(t for t in d["mistakes"] if t["token"] == token)
            runs_ = row["new_runs" if changed else "old_runs"]
            if runs_[0] < RUNS:
                runs_[:] = [runs_[0] + 1, runs_[1] + good]
            return Try(token, tuple(row["old_runs"]), tuple(row["new_runs"]))
        return self._change(how)

    # --- the uses (GAT-R3)

    def sums(self, p: Pair, set_: str) -> Sums | None:
        """GAT-R6 adds up every use of the two versions. Those with other cases, another program or another model cannot be added, so nothing goes on then."""
        def how(d: dict[str, Any]) -> Sums | None:
            ended = sorted((u for u in d["uses"] if u["state"] == "ended" and u["skill"] == p.skill), key=lambda u: u["ended"])
            mine = [u for u in ended if (u["old"], u["new"]) == (p.old, p.new)]
            here = [u for u in ended if (u["set"], u["program"], u["model"]) == (set_, p.program, p.model)]
            if any(u not in here for u in mine):
                raise Told("CONFLICT", "these two versions were measured with other hidden cases, another program or another model, and their uses are added up", "choose that program and model again, or change the page once more")
            if not mine:
                return None
            return Sums([u["number"] for u in mine], sum(u["cases"] for u in mine), sum(u["wins"] for u in mine), sum(u["losses"] for u in mine), here[0]["solved_old"],
                        sum(u["solved_old"] for u in mine), sum(u["solved_new"] for u in mine), all(u["valid"] for u in mine))
        return self._look(how)

    def left(self, p: Pair, set_: str) -> int:
        """How many uses of this set are left for these two versions; one that broke off is there already."""
        def how(d: dict[str, Any]) -> int:
            return max(0, MOST_USES - sum(self._counts(u, p, set_) for u in d["uses"])) + (self._broken(d, p, set_) is not None)
        return self._look(how)

    @staticmethod
    def _counts(u: Mapping[str, Any], p: Pair, set_: str) -> bool:
        """From its beginning on, however it ends."""
        return (u["skill"], u["set"]) == (p.skill, set_)

    def _broken(self, d: Mapping[str, Any], p: Pair, set_: str) -> dict[str, Any] | None:
        return next((u for u in d["uses"] if u["state"] == "running" and (u["skill"], u["set"], u["old"], u["new"], u["program"], u["model"]) == (p.skill, set_, p.old, p.new, p.program, p.model)
                     and (u["by"] == self.me or not self._lives(u["by"]))), None)

    def begin(self, p: Pair, set_: str, cases: int, open_: Mapping[str, Any]) -> dict[str, Any]:
        """Counts a use, before its first session. One of the same two versions, program, model and cases that broke off goes on and stays the same use."""
        def how(d: dict[str, Any]) -> dict[str, Any]:
            u = self._broken(d, p, set_)
            if u is None:
                number = 1 + sum(self._counts(x, p, set_) for x in d["uses"])
                if number > MOST_USES:
                    raise Told("CONFLICT", f"these hidden cases were used {MOST_USES} times, and that is all", "new hidden cases have to be written")
                u = {**dict(zip(("skill", "old", "new", "program", "model"), p)), "set": set_, "number": number, "at": utc_now()[:10], "open": dict(open_), "by": self.me, "state": "running",
                     "seed": secrets.token_hex(8), "cases": cases, "valid": True, "did_old": "." * cases, "did_new": "." * cases}
                d["uses"].append(u)
            u["by"] = self.me
            return dict(u)
        return self._change(how)

    def _mine(self, d: Mapping[str, Any], set_: str, number: int) -> dict[str, Any]:
        return next(u for u in d["uses"] if u["set"] == set_ and u["number"] == number)

    def did(self, set_: str, number: int, changed: bool, results: Mapping[int, bool], valid: bool = True) -> None:
        """What a session has solved, by the places in the order of this use."""
        def how(d: dict[str, Any]) -> None:
            u, k = self._mine(d, set_, number), "did_new" if changed else "did_old"
            bits = list(u[k])
            for place, good in results.items():
                bits[place] = "01"[good]
            u[k], u["valid"] = "".join(bits), u["valid"] and (valid or not changed)
        self._change(how)

    def end(self, set_: str, number: int) -> None:
        """Only its totals stay."""
        def how(d: dict[str, Any]) -> None:
            u = self._mine(d, set_, number)
            pairs = list(zip(u.pop("did_old"), u.pop("did_new")))
            assert all("." not in x for x in pairs)
            del u["seed"]
            u |= {"state": "ended", "wins": pairs.count(("0", "1")), "losses": pairs.count(("1", "0")), "solved_old": sum(a == "1" for a, _ in pairs), "solved_new": sum(b == "1" for _, b in pairs),
                  "ended": 1 + sum(x["state"] == "ended" for x in d["uses"] if x is not u)}
        self._change(how)

    def open_of(self, p: Pair) -> dict[str, Any] | None:
        """How the open cases stood at the last use of these two versions, for the record."""
        return self._look(lambda d: next((dict(u["open"]) for u in reversed(d["uses"]) if (u["skill"], u["old"], u["new"]) == (p.skill, p.old, p.new)), None))


# --- the record (contract C18) ----------------------------------------------------------------------------

RECORD = {"skill": str, "old": str, "new": str, "set": str, "uses": list, "cases": int, "wins": int, "losses": int, "solved": dict, "mistake": dict, "open": dict, "program": str, "model": str, "at": str, "passed": bool}
OPEN_CASES = {"fsh-cards": 70, "fsh-people": 200}


def tenths(solved: int, of: int) -> float:
    return (2000 * solved + of) // (2 * of) / 10


def record_of(p: Pair, set_: str, s: Sums, t: Try, open_: Mapping[str, Any]) -> dict[str, Any]:
    runs_ = len(open_["old"])
    r = {**dict(zip(("skill", "old", "new"), p)), "set": set_, "uses": s.uses, "cases": s.cases, "wins": s.wins, "losses": s.losses, "solved": {"first": s.first, "old": s.old, "new": s.new},
         "mistake": {"runs": RUNS, "old": t.old[1], "new": t.new[1]}, "open": {**{k: tenths(sum(open_[k]), open_["cases"] * runs_) for k in ("old", "new")}, "runs": runs_},
         "program": p.program, "model": p.model, "at": utc_now()[:10]}
    return {**r, "passed": s.passed and t.repaired is True and none_falls(open_["cases"], open_["old"], open_["new"])}


def _record_at(skill: str, version: str) -> Path:
    return config.repo_root() / "evals" / "gates" / f"{skill}-{version}.json"


def _says_passed(r: Any, skill: str, old: str, new: str) -> bool:
    """Whether this record lets the version count: it is about these two versions, and every rule holds for its numbers, worked out again."""
    if not _has(r, RECORD) or (r["skill"], r["old"], r["new"]) != (skill, old, new) or r["passed"] is not True:
        return False
    numbers = (("solved", ("first", "old", "new")), ("mistake", ("runs", "old", "new")))
    if any(r[k].keys() != set(names) or any(type(r[k][n]) is not int or r[k][n] < 0 for n in names) for k, names in numbers) or r["open"].keys() != {"old", "new", "runs"}:
        return False
    uses, s, m, o, n = r["uses"], r["solved"], r["mistake"], r["open"], OPEN_CASES[skill]
    if not uses or any(type(u) is not int or not 1 <= u <= MOST_USES for u in uses) or len(set(uses)) != len(uses) or r["cases"] % len(uses) or r["cases"] < SMALLEST * len(uses):
        return False
    if not (0 <= r["wins"] <= s["new"] <= r["cases"] and 0 <= r["losses"] <= s["old"] <= r["cases"] and s["new"] - s["old"] == r["wins"] - r["losses"] and s["first"] * len(uses) <= r["cases"]):
        return False
    if m["runs"] != RUNS or max(m["old"], m["new"]) > RUNS or o["runs"] not in (1, 3) or any(type(o[k]) not in (int, float) or not 0 <= o[k] <= 100 for k in ("old", "new")):
        return False
    of = n * o["runs"]
    solved = [round(o[k] * of / 100) for k in ("old", "new")]  # a tenth of a point is less than one case, so it names the number of cases
    if any(tenths(x, of) != o[k] for x, k in zip(solved, ("old", "new"))):
        return False
    return (not_worse(r["cases"], r["wins"], r["losses"]) and no_slide(r["cases"], len(uses), s["first"], s["new"]) and repairs(m["old"], m["new"])
            and none_falls(of, solved[:1], solved[1:]))


def has_passed(skill: str, old: str | None, new: str) -> bool:
    """VER-R1: whether a record lies in this fsh that lets `new` take the place of `old`."""
    if skill not in SKILLS or old is None:
        return False
    try:
        return _says_passed(json.loads(_record_at(skill, new).read_text(encoding="utf-8")), skill, old, new)
    except (OSError, ValueError, RecursionError):
        return False


def in_form(r: Any) -> bool:
    """Whether a record can be shown: each field in its form, and no word in it that fsh has not written. It says nothing about whether the version counts."""
    return (_has(r, RECORD) and r["skill"] in SKILLS and all(re.fullmatch("[0-9a-f]{12}", r[k]) for k in ("old", "new")) and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", r["at"]) is not None
            and r["mistake"].keys() == {"runs", "old", "new"} and all(type(n) is int and n >= 0 for n in (r["cases"], r["wins"], r["losses"], *r["mistake"].values())))


def has_failed(skill: str, old: str | None, new: str) -> bool:
    """Whether this fsh holds a record that these two versions were compared and the new one did not pass."""
    try:
        r = json.loads(_record_at(skill, new).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    return in_form(r) and (r["skill"], r["old"], r["new"], r["passed"]) == (skill, old, new, False)


# --- the results on the open cases, which are kept --------------------------------------------------------

class Open(NamedTuple):
    """The open cases of a skill as one set."""

    sum: str
    cases: list[Any]


def open_cases(skill: str) -> Open:
    at = eval_cli.evals_dir()
    if skill == "fsh-people":
        return Open(checksum({"set_c.json": (at / "people" / "set_c.json").read_bytes()}), eval_cli.cases_c())
    files = {f"{s}/{p.relative_to(at / s).as_posix()}": p.read_bytes() for s in ("transform", "dedup") for p in (at / s).rglob("*.json")}
    out = [CardCase(eval_cli.text_of(eval_cli.read(p / "input.json")), eval_cli.read(p / "expected.json")["cards"], 0) for _, p in eval_cli.case_files("transform")]
    for _, p in eval_cli.case_files("dedup"):
        case = eval_cli.read(p)
        out.append(CardCase(eval_cli.text_of_dedup(case), eval_cli.key_of_dedup(case)["cards"], 0))
    return Open(checksum(files), out)


class Kept:
    """`open.json` in the folder of the sessions: what each version has solved of the open cases, for up to three runs. One that is damaged, or was made with other
    pages, another program, model or set, counts as none."""

    def __init__(self, at: Path, p: Pair, of: Open) -> None:
        self.file, self.n = at / "open.json", len(of.cases)
        self.names = {who: "/".join((p.skill, who, of.sum[:16], p.program, p.model)) for who in (p.old, p.new)}

    def _all(self) -> dict[str, Any]:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError, RecursionError):
            return {}

    @staticmethod
    def _seal(name: str, run: Sequence[str]) -> str:
        return sha256(json.dumps([name, list(run)]).encode()).hexdigest()[:16]

    def runs(self, who: str) -> list[str]:
        found = self._all().get(self.names[who])
        good = isinstance(found, dict) and isinstance(rows := found.get("runs"), list) and len(rows) == 3 and all(isinstance(r, str) and len(r) == self.n and not set(r) - set(".01") for r in rows) \
            and found.get("seal") == self._seal(self.names[who], rows)
        return list(found["runs"]) if good else ["." * self.n] * 3

    def did(self, who: str, run: int, results: Mapping[int, bool]) -> None:
        with open(os.open(self.file.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            rows = self.runs(who)
            bits = list(rows[run])
            for place, good in results.items():
                if bits[place] == ".":  # another gate was quicker
                    bits[place] = "01"[good]
            rows[run] = "".join(bits)
            part = self.file.with_suffix(".part")
            part.unlink(missing_ok=True)
            with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600), "w", encoding="utf-8") as f:
                f.write(json.dumps({**self._all(), self.names[who]: {"runs": rows, "seal": self._seal(self.names[who], rows)}}, indent=1) + "\n")
            part.replace(self.file)


# --- the gate itself --------------------------------------------------------------------------------------

class Sessions(Protocol):
    """What plays a session (`fsh.agent.trial.Sessions`). `provider`: who gets the cases, in words for the owner. `at`: the private folder of the sessions."""

    program: str
    model: str
    provider: str
    at: Path

    def cards(self, pages: Mapping[str, str], text: Mapping[str, Any]) -> Did: ...
    def people(self, pages: Mapping[str, str], questions: Sequence[Mapping[str, Any]]) -> Did: ...
    def fits(self, text: Mapping[str, Any]) -> bool: ...


class BrokeOff(Told):
    def __init__(self, part: str) -> None:
        super().__init__("CONFLICT", f"a session of {part} broke off twice, so the gate stops here", "look after the agent program, then type the same command again: it goes on where it stopped")


@contextmanager
def _nothing_told(part: str) -> Iterator[None]:
    """CAS-R1 and CAS-R2: an error, a warning or a line of a log could quote what a session was given. Of an error only its kind goes on."""
    was = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    except Told:
        raise
    except CliError as e:
        raise Told(e.code, f"{part} could not go on", "type the same command again when this is put right: it goes on where it stopped") from None
    except Exception as e:  # noqa: BLE001
        raise Told("INTERNAL", f"{part} could not go on ({type(e).__name__})", "type the same command again: it goes on where it stopped") from None
    finally:
        logging.disable(was)


def _played(part: str, play: Callable[[], Did]) -> Did:
    for _ in range(2):
        if came_to_its_end((did := play()).why):
            return did
    raise BrokeOff(part)


def _units(skill: str, cases: Sequence[int]) -> list[list[int]]:
    """What one session gets: one text, or up to 15 questions."""
    size = 1 if skill == "fsh-cards" else TOGETHER
    return [list(cases[i:i + size]) for i in range(0, len(cases), size)]


class _Table:
    """The cases of one set, put to a session and judged."""

    def __init__(self, skill: str, cases: Sequence[Any], sessions: Sessions) -> None:
        self.skill, self.cases, self.sessions = skill, cases, sessions
        self.asked: dict[int, dict[str, Any]] = {}
        self.settled: dict[int, bool] = {}  # what the matcher settles by itself, the same for both versions
        if skill == "fsh-people":
            verdicts = eval_cli.judged(list(cases))
            q = {x["number"]: x for x in eval_cli.questions(skill, list(cases), verdicts)["questions"]}
            self._behind = eval_cli.people_behind(skill, list(cases), verdicts)
            for i, (number, v) in enumerate(zip(eval_cli._numbers(skill, list(cases)), verdicts)):
                if v.status == "review":
                    self.asked[i] = q[number]
                else:
                    self.settled[i] = eval_cli._right(cases[i], v.person if v.status == "linked" else eval_cli.SOMEBODY_NEW)

    def play(self, pages: Mapping[str, str], cases: Sequence[int], part: str) -> tuple[dict[int, bool], bool]:
        """Which of these cases a session has solved, and whether each of its cards was valid."""
        if self.skill == "fsh-cards":
            case = self.cases[cases[0]]
            did = _played(part, lambda: self.sessions.cards(pages, case.text))
            return {cases[0]: solves_cards(case.cards, case.extras, did.made)}, all(m.valid for m in did.made)
        did = _played(part, lambda: self.sessions.people(pages, [self.asked[i] for i in cases]))
        out = {}
        for i in cases:
            number = self.asked[i]["number"]
            a = did.answers.get(number)
            out[i] = solves_person(self.cases[i], {**a, "person": self._behind[number][a["person"]]} if a and a["as"] == "same" else a)
        return out, True


class Ready(NamedTuple):
    """Everything that is known before the first session."""

    pair: Pair
    pages: Mapping[str, Mapping[str, str]]  # of both versions
    set: Sealed
    open: Open


HIDDEN, OPEN, MISTAKE = "the hidden cases", "the open cases", "the mistake"


def two_versions(conn: Connection, skill: str) -> tuple[str, str, dict[str, Mapping[str, str]]]:
    """The version that the sessions follow, or followed until it was stopped, and the one on the disk, with their pages as they are now."""
    rows, here = versions.look(conn, skill)
    old = versions.in_use(rows)
    if here and rows[here]["state"] not in ("draft", "active"):
        raise CliError("CONFLICT", f"version {here} of {skill} is {rows[here]['state']}: only you bring back one that was in use before", f"`fsh skill activate {skill} {here}`")
    if here is None or old is None or old == here:
        raise CliError("CONFLICT", f"the pages of {skill} on this computer are the version that the sessions follow: there is nothing to compare" if old else f"no version of {skill} was ever active",
                       f"change a page in `skills/{skill}/session/`, or measure this one alone: `fsh skill gate {skill} --first`")
    pages = {v: versions.pages_of(rows[v]) for v in (old, here)}
    if any(not versions.whole(skill, p) for p in pages.values()):
        raise CliError("CONFLICT", f"a page of {skill} is missing in one of the two versions", f"`fsh skill show {skill}` lists them")
    return old, here, pages


def prepare(conn: Connection, skill: str, sessions: Sessions) -> Ready:
    """What has to be in order, or nothing runs."""
    old, new, pages = two_versions(conn, skill)
    at = folder()
    with _nothing_told(HIDDEN):
        try:
            hidden = sealed(skill, at)
        except CliError as e:  # it names places only
            raise Told(e.code, e.message, e.hint, details=e.details) from None
        if skill == "fsh-cards":
            bad = _Faults()
            for i, case in enumerate(hidden.cases, 1):
                if not sessions.fits(case.text):
                    bad.add(f"/case {i}/input.json", "it cannot be stored as a text with its cards")
            if bad.found:
                e = _out_of_order(bad)
                raise Told(e.code, e.message, e.hint, details=e.details)
    return Ready(Pair(skill, old, new, sessions.program, sessions.model), pages, hidden, open_cases(skill))


def run(store: Callable[[], ContextManager[Connection]], skill: str, number: int, sessions: Sessions, *, key: Callable[[mistakes.Mistake], dict[str, Any]], typed: Callable[[str], None]) -> dict[str, Any]:
    """The whole gate. `store` opens the owner's database: it is held only to read the mistake and to keep its key and its counts. `key` asks the owner once what would
    have been right; `typed` shows what will happen and comes back when they have typed the name."""
    with store() as conn:
        mistakes.must_have(conn)
        m = mistakes.take(conn, skill, number)
        ready = prepare(conn, skill, sessions)
        token = mistakes.token_of(conn, skill, number, ready.pair.new) or mistakes.new_token()
        tried = mistakes.tried_by(conn, skill, number)
    p, hidden = ready.pair, ready.set
    with Uses(folder()) as uses:
        tries, sums = uses.tries(p), uses.sums(p, hidden.sum)
        if why := may_run(tries, token):
            raise CliError("CONFLICT", f"this mistake is not run: {why}", "change the page once more: another version may name mistakes again")
        t = next((x for x in tries if x.token == token), Try(token))
        if sums and t.repaired and (said := uses.open_of(p)) and sums.passed:
            return _written(record_of(p, hidden.sum, sums, t, said))  # a break came between the last case and the record
        if sums and not sums.valid:
            raise CliError("CONFLICT", "a card of this version was not valid on the hidden cases, so it cannot pass", "change the page once more")
        if not uses.left(p, hidden.sum):
            raise CliError("CONFLICT", f"these hidden cases were used {MOST_USES} times, and that is all", "new hidden cases have to be written")
        if m.key is None:
            m = m._replace(key=key(m))
        kept, open_table = Kept(sessions.at, p, ready.open), _Table(skill, ready.open.cases, sessions)
        typed(_before(p, t, tried, kept, open_table, hidden, sessions))
        with store() as conn:
            mine = own_run(conn, p)
            mistakes.keep(conn, m, token, p.old, p.new, p.program, p.model, mine)
        t = uses.name(p, token)
        try:
            out = _parts(store, ready, m, t, uses, kept, open_table, sessions)
        except BaseException:
            _end(store, mine, "partial")
            raise
        _end(store, mine, "success")
        return out


def own_run(conn: Connection, p: Pair) -> int:
    """GAT-R4: the gate has a run of its own, whatever run its caller has: the one that changed the page neither does the cases nor judges them."""
    return runs.start_run(conn, "fsh-improve", f"the gate of {p.skill}, version {p.new} against {p.old}", "fsh", p.model)


def _end(store: Callable[[], ContextManager[Connection]], run: int, outcome: str) -> None:
    with store() as conn:
        runs.end_run(conn, run, outcome)


def _before(p: Pair, t: Try, tried: int, kept: Kept, table: _Table, hidden: Sealed, sessions: Sessions) -> str:
    """What the owner reads before they type the name."""
    one = 0 if t.repaired else 2 * RUNS - t.old[0] - t.new[0]
    two = sum(len(_units(p.skill, _left(kept.runs(who)[0], table))) for who in (p.old, p.new))
    three = 2 * len(_units(p.skill, range(len(hidden.cases))))
    before = "No other version has tried this mistake." if not tried else f"{tried} changed version{'s have' if tried > 1 else ' has'} tried this mistake so far."
    return (f"The gate compares version {p.new} of {p.skill}, the pages on this computer, with version {p.old}.\n"
            f"It starts {one + two + three} sessions, one after the other: {one} for the mistake, {two} for the open cases, {three} for the hidden ones. It stops at the first part that fails.\n"
            f"More are started only when the changed version falls on the open cases, which are then done twice more, or when a session breaks off.\n"
            f"All of it goes to {sessions.provider}: the text or the question with the mistake, the open cases and the hidden ones.\n{before}")


def _left(bits: str, table: _Table) -> list[int]:
    return [i for i, b in enumerate(bits) if b == "." and i not in table.settled]


def _parts(store: Callable[[], ContextManager[Connection]], ready: Ready, m: mistakes.Mistake, t: Try, uses: Uses, kept: Kept, open_table: _Table, sessions: Sessions) -> dict[str, Any]:
    p, hidden = ready.pair, ready.set
    out: dict[str, Any] = {"skill": p.skill, "old": p.old, "new": p.new, "passed": False}
    with _nothing_told(MISTAKE):
        t = _mistake(store, ready, m, t, uses, sessions)
    out["mistake"] = {"number": m.number, **{side: {"runs": n, "repaired": k} for side, (n, k) in (("old", t.old), ("new", t.new))}}
    if not t.repaired:
        return {**out, "failed": "mistake", "why": "the active version repairs it by itself 3 times or more: name another one" if t.seldom else "the changed version does not repair the mistake"}
    with _nothing_told(OPEN):
        solved = _open(ready, kept, open_table)
    n = len(ready.open.cases)
    runs_ = len(solved["old"])
    out["open"] = {**{k: tenths(sum(solved[k]), n * runs_) for k in ("old", "new")}, "runs": runs_}
    if not none_falls(n, solved["old"], solved["new"]):
        return {**out, "failed": "open", "why": "it solves fewer of the open cases: the fall is more than 2.0 points"}
    said = {"cases": n, **solved}
    use = uses.begin(p, hidden.sum, len(hidden.cases), said)
    with _nothing_told(HIDDEN):
        _hidden(ready, use, uses, sessions)
        uses.end(hidden.sum, use["number"])
    sums = uses.sums(p, hidden.sum)
    assert sums
    return _written(record_of(p, hidden.sum, sums, t, said), sums)


def _mistake(store: Callable[[], ContextManager[Connection]], ready: Ready, m: mistakes.Mistake, t: Try, uses: Uses, sessions: Sessions) -> Try:
    p = ready.pair
    while t.repaired is None:
        changed = t.old[0] >= RUNS
        pages = ready.pages[p.new if changed else p.old]
        did = _played(MISTAKE, lambda: sessions.cards(pages, {**m.given, "stored": []}) if p.skill == "fsh-cards" else sessions.people(pages, [{**m.given["question"], "number": m.number}]))
        with store() as conn:
            t = uses.ran(t.token, changed, mistakes.solved(conn, m, did))
            try:
                mistakes.count(conn, t.token, (t.old, t.new))
            except CliError as e:
                raise Told(e.code, e.message, e.hint) from None
    return t


def _open(ready: Ready, kept: Kept, table: _Table) -> dict[str, list[int]]:
    """GAT-R2: once, and when the changed version falls by more than 2.0 points, both twice more."""
    p, n = ready.pair, len(ready.open.cases)
    out: dict[str, list[int]] = {"old": [], "new": []}
    for run_ in range(3):
        for side, who in (("old", p.old), ("new", p.new)):
            for unit in _units(p.skill, _left(kept.runs(who)[run_], table)):
                kept.did(who, run_, table.play(ready.pages[who], unit, OPEN)[0])
            out[side].append(kept.runs(who)[run_].count("1") + sum(table.settled.values()))
        if none_falls(n, out["old"], out["new"]) and run_ == 0:
            break
    return out


def _hidden(ready: Ready, use: Mapping[str, Any], uses: Uses, sessions: Sessions) -> None:
    """Both versions in the same order, which is drawn for this use."""
    p, hidden = ready.pair, ready.set
    table, order = _Table(p.skill, hidden.cases, sessions), list(range(use["cases"]))
    random.Random(use["seed"]).shuffle(order)
    done = {False: use["did_old"], True: use["did_new"]}
    for unit in _units(p.skill, range(len(order))):
        for changed in (False, True):
            if left := [place for place in unit if done[changed][place] == "."]:
                solved, valid = table.play(ready.pages[p.new if changed else p.old], [order[place] for place in left], HIDDEN)
                uses.did(hidden.sum, use["number"], changed, {place: solved[order[place]] for place in left}, valid)


def _written(r: dict[str, Any], sums: Sums | None = None) -> dict[str, Any]:
    """The record beside the open cases, for the pull request that changes the skill."""
    at = _record_at(r["skill"], r["new"])
    out: dict[str, Any] = {**r, "record": config.shown_path(at)}
    try:
        at.parent.mkdir(parents=True, exist_ok=True)
        part = at.with_suffix(".part")
        part.write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
        part.replace(at)
    except OSError as e:
        out |= {"record": None, "not_written": os.strerror(e.errno or 0)}
    if not r["passed"]:
        s = r["solved"]
        out |= {"failed": "hidden", "why": "a card of it was not valid" if sums and not sums.valid else "it is worse on the hidden cases" if not not_worse(r["cases"], r["wins"], r["losses"]) else
                f"it is more than 2 in 100 below the first version that was measured on these cases ({s['first']})"}
    return out


# --- a version that has none before it --------------------------------------------------------------------

def first(store: Callable[[], ContextManager[Connection]], skill: str, sessions: Sessions, *, typed: Callable[[str], None]) -> dict[str, Any]:
    """`--first`: the open cases once, against the marks of specs/06-explore-improve-eval.md §3.4. No mistake, no hidden case, no record."""
    with store() as conn:
        rows, here = versions.look(conn, skill)
        old = versions.in_use(rows)
        if here is None or not versions.whole(skill, versions.pages_of(rows[here])):
            raise CliError("CONFLICT", f"a page of {skill} is missing on this computer", "`fsh install` brings it back")
        if old not in (None, here):
            raise CliError("CONFLICT", f"version {old} of {skill} is there before it", f"`fsh skill gate {skill}` lists the mistakes with which the two can be compared")
        pages = versions.pages_of(rows[here])
    of = open_cases(skill)
    table = _Table(skill, of.cases, sessions)
    units = _units(skill, _left("." * len(of.cases), table))
    typed(f"Version {here} of {skill} does the {len(of.cases)} open cases once: {len(units)} sessions, one after the other. They go to {sessions.provider}.\nNo hidden case is used, and nothing changes which version the sessions follow.")
    with store() as conn:
        mine = own_run(conn, Pair(skill, "none", here, sessions.program, sessions.model))
    dids = [_played(OPEN, lambda u=u: sessions.cards(pages, of.cases[u[0]].text) if skill == "fsh-cards" else sessions.people(pages, [table.asked[i] for i in u])) for u in units]  # type: ignore[misc]
    out = _card_marks(dids) if skill == "fsh-cards" else _people_marks(table, dids)
    _end(store, mine, "success")
    return {"skill": skill, "version": here, "program": sessions.program, "model": sessions.model, **out, "passed": all(t["met"] for t in out["targets"].values())}


def _card_marks(dids: Sequence[Did]) -> dict[str, Any]:
    """Scored as `fsh eval score` does it: the outputs of the sessions are laid into its files."""
    import tempfile
    texts, metrics, targets = eval_cli.case_files("transform"), {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        for (name, _), did in zip(texts, dids):
            (Path(tmp) / f"{name}.cards.json").write_text(json.dumps([m.card for m in did.made]), encoding="utf-8")
        for (name, _), did in zip(eval_cli.case_files("dedup"), dids[len(texts):]):
            one = did.made[0] if len(did.made) == 1 else None
            (Path(tmp) / f"{name}.decision.json").write_text(json.dumps({"decision": one and one.decision, "target_card_id": min(one.targets) if one and one.targets else None}), encoding="utf-8")
        for rep in (eval_cli.score_transform(Path(tmp)), eval_cli.score_dedup(Path(tmp))):
            metrics |= rep["metrics"]
            targets |= eval_cli.with_targets(rep)["targets"]
    return {"metrics": metrics, "targets": targets}


def _people_marks(table: _Table, dids: Sequence[Did]) -> dict[str, Any]:
    given = {n: a for did in dids for n, a in did.answers.items()}
    solved, links = dict(table.settled), []
    for i, q in table.asked.items():
        a = given.get(q["number"])
        a = {**a, "person": table._behind[q["number"]][a["person"]]} if a and a["as"] == "same" else a
        solved[i] = solves_person(table.cases[i], a)
        if a and a["as"] == "same":
            links.append(solved[i])
    right = {"after_review": list(solved.values()), "links_after_review": links}
    return {"metrics": {k: {"right": sum(v), "of": len(v)} for k, v in right.items()},
            "targets": {k: {"target": f">= {eval_cli.PEOPLE_TARGETS[k]}", "met": bool(v) and 100 * sum(v) >= round(100 * eval_cli.PEOPLE_TARGETS[k]) * len(v)} for k, v in right.items()}}
