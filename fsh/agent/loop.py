"""The sessions from end to end: who runs (`Agent`), one session of each kind, and the plain loop that takes them in turn while nobody watches.

Whoever asks for a session gets numbers and codes (contract C12), never a word of a page. An address that the agent has named goes into the queue."""

from __future__ import annotations

import json
import os
import time
from itertools import cycle
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, NamedTuple, Sequence
from urllib.parse import urlsplit

from fsh.agent import check, launch
from fsh.agent.launch import CALLS, SECONDS, Ended
from fsh.agent.programs import PROGRAMS, Start
from fsh.core import content, drift, persons, queue, runs, sites, sources, versions
from fsh.core.db import Connection, Row, has, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError

if TYPE_CHECKING:
    from fsh.core import embed
    from fsh.core.sites import Site

PAGES = {"read": ("fsh-read", "read.md"), "learn": ("fsh-read", "learn.md"), "cards": ("fsh-cards", "cards.md"), "people": ("fsh-people", "people.md", "review.md"), "judge": ("fsh-improve", "judge.md")}  # kind -> its skill and what it reads there
TASK = 500  # letters
SHORTEST = 60  # seconds: with less than that left the loop begins no session
LATER = 3600  # seconds until an item that was begun and not finished is handed out again
LEAVE_OUT = frozenset("SITE_OFF SITE_STOPPED SITE_BUSY LOGIN_REQUIRED LOGIN_EXPIRED LIMIT_REACHED LAYOUT_CHANGED".split())  # what holds for the site, not for the one page
BUSY = ("RATE_LIMITED", "BUDGET_EXHAUSTED")  # what holds for every page of a host


# --- the agent program that the user has chosen -----------------------------------------------------------

class Agent(NamedTuple):
    """A program that may start: `argv` and `env` are what the check has passed."""

    program: str
    version: str
    model: str
    argv: Callable[[Start], Sequence[str]]
    env: Callable[[str], Mapping[str, str]]  # for the folder of passing files


def _settings() -> Path:
    return launch.state_folder() / "program.json"


def use(program: str, model: str, key_from: str) -> check.Checked:
    """The user's choice. The program is checked now, so that a later session does not wait for it. Of a key only the name of its variable is kept."""
    if program not in PROGRAMS:
        raise CliError("USAGE", f"fsh knows no agent program `{program}`", f"one of {', '.join(PROGRAMS)}")
    if key_from and not launch.KEY.fullmatch(key_from):
        raise CliError("USAGE", "this is no name of a variable with a key", "give the name, not the key: --key-from ANTHROPIC_API_KEY")
    _, passed = check.may_start(program, model)
    check.write(_settings(), {"program": program, "model": model, "key_from": key_from})
    return passed


def chosen() -> Agent:
    """The program of the user, as it is on the disk now and as its check has passed it."""
    try:
        had = json.loads(_settings().read_text(encoding="utf-8"))
        name, model, key = str(had["program"]), str(had["model"]), str(had["key_from"])
        program = PROGRAMS[name]
    except (OSError, ValueError, KeyError, TypeError):
        raise CliError("AGENT_MISSING", "no agent program is chosen", f"`fsh agent use <program>`, one of {', '.join(PROGRAMS)}") from None
    if key and not os.environ.get(key):
        raise CliError("AGENT_MISSING", f"the variable {key}, which holds the key of {name}, is not set here", "set it for this command, or choose again with `fsh agent use`")
    found, passed = check.may_start(name, model)
    return Agent(name, passed.version, passed.model, lambda s: [str(found.path), *program.argv(s)], lambda tmp: launch.environment(os.environ, tmp, program.folder, key, program.fixed))


# --- one session ------------------------------------------------------------------------------------------

def follow(conn: Connection, skill: str) -> versions.Follows:
    """The version whose pages a session gets (VER-R1). Questions about people go on with a frozen one, and then every answer is a proposal."""
    try:
        return versions.follow(conn, skill)
    except CliError as e:
        if e.code == "CONFLICT" and skill == "fsh-people" and (frozen := drift.frozen_people(conn)):
            return frozen
        raise


def _prompt(conn: Connection, kind: str, **words: str) -> tuple[str, versions.Follows]:
    """The instructions as the store keeps them for the active version (VER-R1)."""
    follows = follow(conn, PAGES[kind][0])
    text = instructions(kind, follows.pages)
    for name, word in words.items():
        text = text.replace("{" + name + "}", word)
    return text, follows


def instructions(kind: str, pages: Mapping[str, str]) -> str:
    return "\n\n".join(pages[n].strip() for n in PAGES[kind][1:]) + "\n"


class _Row:
    """The line of `agent_sessions`. `task` is what the caller has asked for."""

    def __init__(self, conn: Connection, run: int, kind: str, agent: Agent, follows: versions.Follows, site: str | None = None, content_id: str | None = None, task: str | None = None) -> None:
        self.conn = conn
        with transaction(conn):
            self.id = int(conn.execute(
                "INSERT INTO agent_sessions (run_id, kind, site, content_id, task, program, program_version, model, prompt_version, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run, kind, site, content_id, task, agent.program, agent.version, agent.model or "default", follows.version, utc_now())).lastrowid or 0)

    def end(self, report: Mapping[str, Any], ended: Ended | None, stopped: str | None) -> None:
        with transaction(self.conn):
            self.conn.execute("UPDATE agent_sessions SET finished_at = ?, result = ?, stopped = ?, items = ?, calls = ?, refused = ?, blocked = ? WHERE id = ?",
                              (utc_now(), report["result"], stopped, report["items"], ended.calls if ended else 0, ended.refused if ended else 0, report["blocked"], self.id))


def _stopped(report: Mapping[str, Any], ended: Ended) -> str | None:
    """The one code for the caller: why there was no `done`, or what the site has said."""
    return report["stopped"] or {"done": None, "calls": "CALLS_USED", "time": "TIME_USED"}.get(ended.why, "AGENT_ENDED")


def why_nothing(conn: Connection, sessions: Sequence[Mapping[str, Any]]) -> list[str]:
    """One warning when a program ended by itself before its first call, however many sessions went that way. What it printed is thrown away, so fsh knows
    only the likely reason."""
    mute = next((s["session"] for s in sessions if s["stopped"] == "AGENT_ENDED" and not s["calls"]), None)
    if mute is None:
        return []
    name = conn.execute("SELECT program FROM agent_sessions WHERE id = ?", (mute,)).fetchone()[0]
    return [f"`{name}` ended before its first call, most often because nobody is signed in there: start `{name}` once yourself and sign in, then run the same command again"]


def _start(agent: Agent, tools: launch.Tools, prompt: str, seconds: float) -> Ended:
    session = launch.Session(tools, CALLS, seconds)
    return launch.run(tools, lambda socket: agent.argv(Start(socket, Path(socket).with_name("work"), prompt, agent.model)), agent.env, session=session)


def task_of(text: str) -> str:
    """What the caller wants to have read: one line."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    if not line or len(line) > TASK:
        raise CliError("USAGE", f"say in 1 to {TASK} characters what to read")
    return line


def read(conn: Connection, site: Site, task: str, agent: Agent, run: int, address: str = "", seconds: float = SECONDS, item: int | None = None) -> tuple[dict[str, Any], list[str]]:
    """One reading session: the answer for the caller, and the ids of the texts that were new, for the loop. With an `address` its page is open before the
    program starts: the address may come from a page, and stands neither in a list of processes nor in the row."""
    from fsh.browser.reader import Reader
    new: list[str] = []
    row: _Row | None = None

    def store(record: dict[str, Any]) -> str | None:
        if drift.Paused(conn).author(site.name, (record.get("author") or {}).get("handle")):  # also when its page came up on the way to another one
            raise CliError("CONFLICT", "this author is paused")
        kept = content.add_read(conn, record, run, session=row.id if row else None)
        if kept:
            new.append(kept)
        return kept

    prompt, follows = _prompt(conn, "read", site=site.name, task=task, start="A page of the site is open already: begin with `look`." if address else "No page is open yet: begin with `find` or `open`; `open` takes `/` for the front page.")
    reader = Reader(site, run, store)
    ended, stopped = None, "INTERRUPTED"
    try:
        row = _Row(conn, run, "read", agent, follows, site=site.name, task=f"queue item {item}" if item else task)
        try:
            with reader._browser.within(seconds + 1):  # a page that hangs is ended with its session
                first = reader.call("open", {"address": address}) if address else ""
                if first.startswith("REFUSED"):
                    stopped = first.split()[1].rstrip(":")
                else:
                    ended = _start(agent, reader, prompt, seconds)
                    stopped = _stopped(reader.report(), ended)
        finally:
            report = reader.report()
            row.end(report, ended, stopped)
    finally:
        reader.close()
    numbers = _enqueue(conn, site, report["next"], row.id, run)
    return {"session": row.id, "site": site.name, "items": report["items"], "result": report["result"], "next": numbers, "stopped": stopped, "calls": ended.calls if ended else 0, "blocked": report["blocked"]}, new


def _enqueue(conn: Connection, site: Site, addresses: Sequence[str], session: int, run: int) -> list[int]:
    out = []
    for a in addresses:
        try:
            out.append(queue.add(conn, {"target": a, "target_kind": "url", "platform": site.name, "action": "fetch", "origin": "search_result", "origin_ref": f"{queue.SESSION}{session}",
                                        "reason": "named by a reading session"}, run)["id"])
        except CliError as e:
            if e.code != "GONE":  # the user has forgotten it
                raise
    return out


def cards(conn: Connection, content_id: str, agent: Agent, run: int, seconds: float = SECONDS, vectors: embed.Vectors | None = None) -> dict[str, Any]:
    """One card session."""
    from fsh.agent.cards import Cards
    prompt, follows = _prompt(conn, "cards")
    tools = Cards(conn, content_id, run, vectors, follows)
    ended, stopped = None, "INTERRUPTED"
    row: _Row | None = None
    try:
        row = _Row(conn, run, "cards", agent, follows, content_id=content_id)
        ended = _start(agent, tools, prompt, seconds)
        stopped = _stopped(tools.report(), ended)
    finally:
        tools.close()
        if row:
            row.end(tools.report(), ended, stopped)
    draw(conn, run)
    report = tools.report()
    return {"session": row.id, "site": None, "content": content_id, "items": report["items"], "result": report["result"], "next": [], "stopped": stopped, "calls": ended.calls, "blocked": 0}


def people(conn: Connection, agent: Agent, run: int, seconds: float = SECONDS) -> dict[str, Any]:
    """One session for the open questions about people, best hints first."""
    from fsh.agent.people import People
    prompt, follows = _prompt(conn, "people")
    return _answers(conn, "people", People(conn, run, follows, isinstance(follows, drift.Frozen)), prompt, follows, agent, run, seconds)


def judge(conn: Connection, agent: Agent, run: int, seconds: float = SECONDS) -> dict[str, Any]:
    """One session that says of the cards of the samples whether they are right."""
    from fsh.agent.judge import Judge
    prompt, follows = _prompt(conn, "judge")
    return _answers(conn, "judge", Judge(conn, run, follows), prompt, follows, agent, run, seconds)


def _answers(conn: Connection, kind: str, tools: launch.Tools, prompt: str, follows: versions.Follows, agent: Agent, run: int, seconds: float) -> dict[str, Any]:
    ended, stopped = None, "INTERRUPTED"
    row = _Row(conn, run, kind, agent, follows)
    try:
        ended = _start(agent, tools, prompt, seconds)
        stopped = _stopped(tools.report(), ended)
    finally:
        row.end(tools.report(), ended, stopped)
    report = tools.report()
    return {"session": row.id, "site": None, "items": report["items"], "result": report["result"], "next": [], "stopped": stopped, "calls": ended.calls, "blocked": 0}


def draw(conn: Connection, run: int) -> None:
    """The samples that are due (SMP-R1). A database of before has none."""
    if has(conn, "samples"):
        drift.draw(conn, run)
        drift.draw_people(conn, run)


def learn(conn: Connection, site: Site, agent: Agent, run: int, seconds: float = SECONDS) -> dict[str, Any]:
    """One session that works out the marks of a site again; it stores no text."""
    from fsh.browser import steps
    from fsh.browser.learn import Learner
    prompt, follows = _prompt(conn, "learn", site=site.name)
    tools, ended, stopped, row = Learner(site, run), None, "INTERRUPTED", None
    try:
        row = _Row(conn, run, "learn", agent, follows, site=site.name, task="learn the marks of its posts; nothing is stored")
        try:
            with tools._browser.within(seconds + 1):
                ended = _start(agent, tools, prompt, seconds)
            stopped = _stopped(tools.report(), ended)
        finally:
            row.end(tools.report(), ended, stopped)
    finally:
        tools.close()
    report, now = tools.report(), steps.of(site.name)
    assert now
    return {"session": row.id, "site": site.name, "items": 0, **report["learned"], "layout": dict(steps.shown(now)), "stopped": stopped, "calls": ended.calls if ended else 0, "blocked": report["blocked"]}


# --- an item of the queue ---------------------------------------------------------------------------------

def site_of(item: Mapping[str, Any]) -> Site:
    """The site to which an item belongs: by the host of its address, else by its platform."""
    added = sites.added_hosts()
    if item["target_kind"] != "url":
        return sites.find(item["platform"] or "", added)
    host = sources.host_name(urlsplit(item["target"]).hostname or "")
    if own := next((s for s in sites.every(added) if any(sources.names(host, h) for h in s.hosts)), None):
        return own
    entry = sources.owner(host)
    return sites.of_entry(entry) if entry and not entry.per_host else sites.of_page(host)


def take(conn: Connection, item: int, run: int) -> dict[str, Any]:
    """One item by its number, by the rules of every hand-out (QUE-R1 to QUE-R3). A run that has it already keeps it."""
    row = conn.execute("SELECT * FROM explore_queue WHERE id = ?", (item,)).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"queue item {item} not found")
    drift.pass_over(conn, row)
    if row["status"] in ("done", "failed", "skipped"):
        queue.update(conn, item, "pending")  # asked for once more: new work
    with transaction(conn):
        now = utc_now()
        r = conn.execute("SELECT * FROM explore_queue WHERE id = ?", (item,)).fetchone()
        old = runs.lease_of(conn, "queue", item, r["status"] == "in_progress")
        if old.held(now) and old.run == run:
            return dict(r)
        said, lease = runs.ask(old, run, now)
        if said == "handed":
            runs.keep_lease(conn, "queue", item, lease, now)
            conn.execute("UPDATE explore_queue SET status = 'in_progress', attempts = attempts + 1, updated_at = ? WHERE id = ?", (now, item))
            return dict(r)
    raise CliError("CONFLICT", f"queue item {item} is with run {old.run} until {old.ends_at}" if said == "held" else f"queue item {item} was handed out {old.hand_outs} times and never finished",
                   "take another one, or name the run that has it with --run" if said == "held" else f"`fsh queue update {item} --status pending` lets it begin again")


def read_item(conn: Connection, item: Mapping[str, Any], agent: Agent, run: int, seconds: float = SECONDS) -> tuple[dict[str, Any], list[str]]:
    """One reading session for an item that this run holds, and the end of the item: one that was begun and not finished goes back."""
    def end(status: str, why: str | None = None, wait: int | None = None) -> None:
        queue.update(conn, item["id"], status, why, wait, run)
    url = item["target_kind"] == "url"
    try:
        site = site_of(item)
        answer, new = read(conn, site, "what the open page shows, and what belongs to it" if url else task_of(item["target"][:TASK]), agent, run, item["target"] if url else "", seconds, item["id"])
    except CliError as e:
        if e.code in LEAVE_OUT or e.code in ("BROWSER_UNAVAILABLE", "BROWSER_MISSING", "GUARD_OFF"):
            end("deferred", e.code, LATER)
        else:
            end("failed", e.code)
        raise
    except BaseException:
        end("pending", "INTERRUPTED")
        raise
    if answer["stopped"] is None:
        end("failed" if answer["result"] == "not_readable" else "done", "not_readable" if answer["result"] == "not_readable" else None)
    elif answer["stopped"] in ("URL_REFUSED", "NOT_FOUND"):
        end("skipped", answer["stopped"])
    else:
        end("deferred", answer["stopped"], LATER)
    return answer, new


def fetch_item(conn: Connection, item: Mapping[str, Any], run: int) -> dict[str, Any]:
    """An item of an open source: its reader fetches it, and no program starts. The end of the item is as with a session."""
    from fsh.commands import read as readers
    code, wait = None, None
    source = readers.reader_of(item)
    try:
        readers.of_item(conn, item["id"], run, True, "session")
    except CliError as e:
        code, wait = e.code, e.retry_after_sec
    except BaseException:
        queue.update(conn, item["id"], "pending", "INTERRUPTED", None, run)
        raise
    if code is None:
        queue.update(conn, item["id"], "done", None, None, run)
    elif code in ("URL_REFUSED", "NOT_FOUND", "GONE", "UNSUPPORTED"):
        queue.update(conn, item["id"], "skipped", code, None, run)
    else:
        queue.update(conn, item["id"], "deferred", code, wait or LATER, run)
    return {"item": item["id"], "source": source, "stopped": code}


# --- the loop ---------------------------------------------------------------------------------------------

TURNS = ("judge", "cards", "read", "people")


def _host(item: Mapping[str, Any]) -> str | None:
    return urlsplit(item["target"]).hostname if item["target_kind"] == "url" else None


class _Loop:
    """What the next session of each kind is, and what is left out until the end."""

    def __init__(self, conn: Connection, run: int, agent: Callable[[], Agent], vectors: embed.Vectors | None) -> None:
        self.conn, self.run, self.agent, self.vectors = conn, run, agent, vectors
        self.did: list[dict[str, Any]] = []
        self.fetched: list[dict[str, Any]] = []
        self.left_out: dict[str, str] = {}  # a site, a source or a skill -> why
        self.tried: set[str] = set()
        self._tried_steps: set[str] = set()  # sites whose marks this loop has looked after
        self._busy: set[str | None] = set()  # hosts of open sources; the caller gets no name of one, because a page may have named it
        self._where: dict[tuple[str | None, str | None], tuple[str, bool] | None] = {}

    def turn(self, kind: str, seconds: float) -> bool:
        """One session or one item of this kind. False: nothing of it waits."""
        skill = PAGES[kind][0]
        if skill not in self.left_out:
            try:
                follow(self.conn, skill)
            except CliError as e:
                self.left_out[skill] = e.code  # no version of it is active: the other kinds go on
        if kind == "judge":
            draw(self.conn, self.run)  # somebody may judge them although no session does
        if kind == "read":
            return self._read(seconds)
        return skill not in self.left_out and {"judge": self._judge, "cards": self._cards, "people": self._people}[kind](seconds)

    def _judge(self, seconds: float) -> bool:
        if "judge" in self.tried or not has(self.conn, "samples") or not drift.for_judge(self.conn):
            return False
        self.did.append(judge(self.conn, self.agent(), self.run, seconds))
        if not self.did[-1]["items"]:
            self.tried.add("judge")  # the same cards would come again
        return True

    def _cards(self, seconds: float) -> bool:
        """A text that has no cards yet, the newest first: also one that an earlier loop could not finish. Those of a paused source wait (DRF-R3)."""
        paused = drift.Paused(self.conn)
        for (text,) in self.conn.execute("SELECT id FROM contents WHERE process_status IN ('new', 'processing') ORDER BY fetched_at DESC, id").fetchall():
            if text in self.tried or paused.text(text):
                continue
            self.tried.add(text)
            ready = self.agent()  # before anything is taken: a program that changed or was put away begins no session
            try:
                self.did.append(cards(self.conn, text, ready, self.run, seconds, self.vectors))
            except CliError as e:
                if e.code != "CONFLICT":  # another run has it
                    raise
                continue
            return True
        return False

    def _people(self, seconds: float) -> bool:
        if "people" in self.tried or not persons.review_list(self.conn, "open", 1)["reviews"]:
            return False
        self.did.append(people(self.conn, self.agent(), self.run, seconds))
        if not self.did[-1]["items"]:
            self.tried.add("people")  # the same questions would come again
        return True

    def _belongs(self, item: Mapping[str, Any]) -> tuple[str, bool] | None:
        """The site or the open source of an item, and whether only a session reads it. None: an agent has to say what to do with it."""
        from fsh.commands import read as readers
        if (key := (item["platform"], _host(item))) not in self._where:
            try:
                self._where[key] = (readers.reader_of(item), False)
            except CliError as e:
                try:
                    self._where[key] = (site_of(item).name, True) if e.code == "SITE_OFF" or item["platform"] in sites.added_hosts() else None
                except CliError:
                    self._where[key] = None
        return self._where[key]

    def _learn(self, on: set[str], ready: Agent, seconds: float) -> bool:
        """The marks of a site are worked out again before an item of it is taken, when they are broken or their check is due, and at most once a day. After that
        its items are taken as always: while the marks are broken nothing is read by them, so the first item puts itself off and the site is left out."""
        from fsh.browser import steps
        looks = {name for name in on - set(self.left_out) - self._tried_steps if steps.wants(name)}
        waits: list[str] = []
        if looks:
            queue.next_items(self.conn, 1, None, self.run, only=lambda r: bool((there := self._belongs(r)) and there[1] and there[0] in looks and waits.append(there[0])))  # takes none, and says for which one an item waits
        if not waits:
            return False
        name = waits[0]
        self._tried_steps.add(name)
        did = has(self.conn, "learn_tries") and drift.may_learn(self.conn, name, self.run)
        if did:
            try:
                self.did.append(learn(self.conn, sites.find(name, sites.added_hosts()), ready, self.run, seconds))
            except CliError as e:
                if e.code not in LEAVE_OUT:
                    raise
                self.left_out[name] = e.code
        return did

    def _wanted(self, on: set[str]) -> Callable[[Row], bool]:
        def wanted(r: Row) -> bool:
            there = self._belongs(r)
            if there is None or there[0] in self.left_out:
                return False
            if there[1]:
                return there[0] in on and "fsh-read" not in self.left_out
            return r["action"] != "search" and r["target_kind"] not in ("person", "query", "book") and _host(r) not in self._busy  # what a search finds, and who a name is, only an agent can say
        return wanted

    def _read(self, seconds: float) -> bool:
        """The next item: of a site with a warning in a session, when it is on, and of an open source without one."""
        with sites.opened(make=False) as db:
            on = {s.name for s in sites.every(sites.added_hosts()) if sites.state(sites._row(db, s.name), s)[0] == "on"}
        ready = self.agent() if on else None
        if ready and "fsh-read" not in self.left_out and self._learn(on, ready, seconds):
            return True
        items = queue.next_items(self.conn, 1, None, self.run, only=self._wanted(on))
        if not items:
            return False
        there = self._belongs(items[0])
        assert there
        name, own = there
        if not own:
            self.fetched.append(fetch_item(self.conn, items[0], self.run))
            if self.fetched[-1]["stopped"] in BUSY:
                self._busy.add(_host(items[0]) or name)
            return True
        assert ready
        try:
            self.did.append(read_item(self.conn, items[0], ready, self.run, seconds)[0])
        except CliError as e:
            if e.code in LEAVE_OUT:
                self.left_out[name] = e.code
            elif e.code not in ("URL_REFUSED", "NOT_FOUND", "USAGE"):
                raise
        else:
            if self.did[-1]["stopped"] in LEAVE_OUT:
                self.left_out[name] = self.did[-1]["stopped"]
        return True


def go(conn: Connection, seconds: float, agent: Callable[[], Agent], run: int, clock: Callable[[], float] = time.monotonic, vectors: embed.Vectors | None = None) -> dict[str, Any]:
    """One after the other until the time is up or nothing waits, in turn: the cards of a sample, a text without cards, an item of the queue, questions about people. A kind of which nothing
    waits is passed over. A stopped site is left out, the others go on. Two programs in a row that end without `done` end the loop, because the third would, too."""
    until, empty = clock() + seconds, 0
    work, ended = _Loop(conn, run, agent, vectors), "TIME"
    try:
        for kind in cycle(TURNS):
            if (left := until - clock()) < SHORTEST:
                break
            empty = 0 if work.turn(kind, min(left, SECONDS)) else empty + 1
            if empty == len(TURNS):
                ended = "EMPTY"
                break
            if [a["stopped"] for a in work.did[-2:]] == ["AGENT_ENDED"] * 2:
                ended = "AGENT_ENDED"
                break
    except KeyboardInterrupt:
        ended = "INTERRUPTED"
    return {"sessions": work.did, "fetched": work.fetched, "ended": ended, "left_out": work.left_out}
