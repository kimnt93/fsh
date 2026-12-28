"""The sessions from end to end: who runs (`Agent`), one reading session, one card session, and the plain loop that does both while nobody watches.

Whoever asks for a session gets numbers and codes (contract C12), never a word of a page. An address that the agent has named goes into the queue."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping, NamedTuple, Sequence
from urllib.parse import urlsplit

from fsh.agent import check, launch
from fsh.agent.launch import CALLS, SECONDS, Ended
from fsh.agent.programs import PROGRAMS, Start
from fsh.core import content, queue, runs, sites, sources
from fsh.core.db import transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError

if TYPE_CHECKING:
    from fsh.core import embed
    from fsh.core.sites import Site

PROMPTS = Path(__file__).with_name("prompts")
TASK = 500  # letters
SHORTEST = 60  # seconds: with less than that left the loop begins no session
LATER = 3600  # seconds until an item that was begun and not finished is handed out again
LEAVE_OUT = frozenset("SITE_OFF SITE_STOPPED SITE_BUSY LOGIN_REQUIRED LOGIN_EXPIRED LIMIT_REACHED LAYOUT_CHANGED".split())  # what holds for the site, not for the one page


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

def _prompt(kind: str, **words: str) -> tuple[str, str]:
    """The instructions, and their version."""
    text = (PROMPTS / f"{kind}.md").read_text(encoding="utf-8")
    version = hashlib.sha256(text.encode()).hexdigest()[:8]
    for name, word in words.items():
        text = text.replace("{" + name + "}", word)
    return text, version


class _Row:
    """The line of `agent_sessions`. `task` is what the caller has asked for."""

    def __init__(self, conn: sqlite3.Connection, run: int, kind: str, agent: Agent, version: str, site: str | None = None, content_id: str | None = None, task: str | None = None) -> None:
        self.conn = conn
        with transaction(conn):
            self.id = int(conn.execute(
                "INSERT INTO agent_sessions (run_id, kind, site, content_id, task, program, program_version, model, prompt_version, started_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run, kind, site, content_id, task, agent.program, agent.version, agent.model or "default", version, utc_now())).lastrowid or 0)

    def end(self, report: Mapping[str, Any], ended: Ended | None, stopped: str | None) -> None:
        with transaction(self.conn):
            self.conn.execute("UPDATE agent_sessions SET finished_at = ?, result = ?, stopped = ?, items = ?, calls = ?, refused = ?, blocked = ? WHERE id = ?",
                              (utc_now(), report["result"], stopped, report["items"], ended.calls if ended else 0, ended.refused if ended else 0, report["blocked"], self.id))


def _stopped(report: Mapping[str, Any], ended: Ended) -> str | None:
    """The one code for the caller: why there was no `done`, or what the site has said."""
    return report["stopped"] or {"done": None, "calls": "CALLS_USED", "time": "TIME_USED"}.get(ended.why, "AGENT_ENDED")


def _start(agent: Agent, tools: launch.Tools, prompt: str, seconds: float) -> Ended:
    session = launch.Session(tools, CALLS, seconds)
    return launch.run(tools, lambda socket: agent.argv(Start(socket, Path(socket).with_name("work"), prompt, agent.model)), agent.env, session=session)


def task_of(text: str) -> str:
    """What the caller wants to have read: one line."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    if not line or len(line) > TASK:
        raise CliError("USAGE", f"say in 1 to {TASK} characters what to read")
    return line


def read(conn: sqlite3.Connection, site: Site, task: str, agent: Agent, run: int, address: str = "", seconds: float = SECONDS, item: int | None = None) -> tuple[dict[str, Any], list[str]]:
    """One reading session: the answer for the caller, and the ids of the texts that were new, for the loop. With an `address` its page is open before the
    program starts: the address may come from a page, and stands neither in a list of processes nor in the row."""
    from fsh.browser.reader import Reader
    new: list[str] = []
    row: _Row | None = None

    def store(record: dict[str, Any]) -> str | None:
        kept = content.add_read(conn, record, run, session=row.id if row else None)
        if kept:
            new.append(kept)
        return kept

    prompt, version = _prompt("read", site=site.name, task=task, start="A page of the site is open already: begin with `look`." if address else "No page is open yet: begin with `find` or `open`; `open` takes `/` for the front page.")
    reader = Reader(site, run, store)
    ended, stopped = None, "INTERRUPTED"
    try:
        row = _Row(conn, run, "read", agent, version, site=site.name, task=f"queue item {item}" if item else task)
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


def _enqueue(conn: sqlite3.Connection, site: Site, addresses: Sequence[str], session: int, run: int) -> list[int]:
    out = []
    for a in addresses:
        try:
            out.append(queue.add(conn, {"target": a, "target_kind": "url", "platform": site.name, "action": "fetch", "origin": "search_result", "origin_ref": f"{queue.SESSION}{session}",
                                        "reason": "named by a reading session"}, run)["id"])
        except CliError as e:
            if e.code != "GONE":  # the user has forgotten it
                raise
    return out


def cards(conn: sqlite3.Connection, content_id: str, agent: Agent, run: int, seconds: float = SECONDS, vectors: embed.Vectors | None = None) -> dict[str, Any]:
    """One card session."""
    from fsh.agent.cards import Cards
    prompt, version = _prompt("cards")
    tools = Cards(conn, content_id, run, vectors)
    ended, stopped = None, "INTERRUPTED"
    row: _Row | None = None
    try:
        row = _Row(conn, run, "cards", agent, version, content_id=content_id)
        ended = _start(agent, tools, prompt, seconds)
        stopped = _stopped(tools.report(), ended)
    finally:
        tools.close()
        if row:
            row.end(tools.report(), ended, stopped)
    report = tools.report()
    return {"session": row.id, "site": None, "content": content_id, "items": report["items"], "result": report["result"], "next": [], "stopped": stopped, "calls": ended.calls, "blocked": 0}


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


def take(conn: sqlite3.Connection, item: int, run: int) -> dict[str, Any]:
    """One item by its number, by the rules of every hand-out (QUE-R1 to QUE-R3). A run that has it already keeps it."""
    row = conn.execute("SELECT status FROM explore_queue WHERE id = ?", (item,)).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"queue item {item} not found")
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


def read_item(conn: sqlite3.Connection, item: Mapping[str, Any], agent: Agent, run: int, seconds: float = SECONDS) -> tuple[dict[str, Any], list[str]]:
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


# --- the loop ---------------------------------------------------------------------------------------------

def _waiting(conn: sqlite3.Connection, tried: set[str]) -> str | None:
    """A text of the browser that has no cards yet: also one that an earlier loop could not finish."""
    for r in conn.execute("SELECT c.id FROM browser_texts b JOIN contents c ON c.id = b.content_id WHERE c.process_status IN ('new', 'processing') ORDER BY b.read_at, c.id"):
        if r[0] not in tried:
            return r[0]
    return None


def _on(conn: sqlite3.Connection, left_out: Mapping[str, str]) -> list[str]:
    """The sites with a warning that are on, the one with the most urgent item first."""
    with sites.opened(make=False) as db:
        on = [s.name for s in sites.every(sites.added_hosts()) if s.name not in left_out and sites.state(sites._row(db, s.name), s)[0] == "on"]
    best = {r[0]: r[1] for r in conn.execute("SELECT platform, max(priority) FROM explore_queue WHERE status IN ('pending', 'deferred', 'in_progress') GROUP BY platform")}
    return sorted((n for n in on if n in best), key=lambda n: -best[n])


def go(conn: sqlite3.Connection, seconds: float, agent: Callable[[], Agent], run: int, clock: Callable[[], float] = time.monotonic, vectors: embed.Vectors | None = None) -> dict[str, Any]:
    """One session after the other until the time is up or nothing waits: first the texts without cards, then the next item whose site is on. A stopped
    site is left out, the others go on. Two programs in a row that end without `done` end the loop, because the third would, too."""
    until, dead = clock() + seconds, 0
    did: list[dict[str, Any]] = []
    left_out: dict[str, str] = {}
    tried: set[str] = set()
    ended = "TIME"
    try:
        while (left := until - clock()) >= SHORTEST:
            left = min(left, SECONDS)
            answer = None
            ready = agent()  # before anything is taken: a program that changed or was put away begins no session
            if text := _waiting(conn, tried):
                tried.add(text)
                try:
                    answer = cards(conn, text, ready, run, left, vectors)
                except CliError as e:
                    if e.code != "CONFLICT":  # another run has it
                        raise
                    continue
            else:
                for name in _on(conn, left_out):
                    if not (items := queue.next_items(conn, 1, name, run)):
                        left_out[name] = "EMPTY"
                        continue
                    try:
                        answer, _ = read_item(conn, items[0], ready, run, left)
                    except CliError as e:
                        if e.code in LEAVE_OUT:
                            left_out[name] = e.code
                        elif e.code not in ("URL_REFUSED", "NOT_FOUND", "USAGE"):
                            raise
                    else:
                        if answer["stopped"] in LEAVE_OUT:
                            left_out[name] = answer["stopped"]
                    break
                else:
                    ended = "EMPTY"
                    break
            if answer:
                did.append(answer)
                dead = dead + 1 if answer["stopped"] == "AGENT_ENDED" else 0
                if dead == 2:
                    ended = "AGENT_ENDED"
                    break
    except KeyboardInterrupt:
        ended = "INTERRUPTED"
    return {"sessions": did, "ended": ended, "left_out": {n: c for n, c in left_out.items() if c != "EMPTY"}}
