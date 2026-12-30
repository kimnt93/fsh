"""The store behind the page when it is tried in two browsers: small, invented, and hostile. Every text that a stranger can have written holds a script, a picture
and marks that turn text around; every address that can be one is a `javascript:` or a `data:` one once. And beside each full row stands one in which everything
is missing that may be missing, so an answer has every form that it can have."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fsh.core import cards, content, contradictions, migrations, persons, vocab
from fsh.core.db import connect
from fsh.core.ids import utc_now
from fsh.core.runs import start_run
from tests.integration.test_text_lock import SEED

FULL, BARE = "ada-example", "ben-example"
OPEN, READ, EMPTY = "web:0000000000000001", "web:0000000000000002", "web:0000000000000003"
HIDDEN = "nobody but the owner reads this sentence of a page"  # stands only in the text and in a quote that the browser has read
RAN = "window.__ran = 1"
USED, FULL_CARD, BARE_CARD = "aaaaaaaaaaa2", 7000001, 7000002  # the instructions for cards that are in use, and two cards of a sample


def bad(where: str) -> str:
    """A text that does harm wherever it is more than letters. `where` comes back on the screen."""
    return f"{where} <img src=x onerror=\"{RAN}\"><script>{RAN}</script><svg onload=\"{RAN}\"> ${{{RAN}}} \u202ednuora\u2066 \x1b[31m\x07 </style><!--"


def row(db: sqlite3.Connection, table: str, **values: Any) -> int:
    values = {k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in values.items()}
    return int(db.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values())).lastrowid or 0)


def build(path: Path) -> dict[str, Any]:
    """The store at `path`, and the numbers of its rows."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    migrations.migrate(db)
    run = start_run(db, "test", bad("goal"), "manual", "test-model")
    vocab.add(db, json.loads(SEED.read_text(encoding="utf-8")), run)
    db.execute("UPDATE vocabulary SET label = ? WHERE term = 'breakout'", (bad("term"),))

    # people
    row(db, "persons", id=FULL, canonical_name=bad("Ada Example"), bio=bad("bio"), profession="trader", affiliation=bad("firm"), homepage=f"javascript:{RAN}", relevance=bad("relevance"), external_ids={"orcid": "0000-0002-1825-0097"})
    row(db, "persons", id=BARE, canonical_name="Ben Example")
    row(db, "persons", id="cleo-example", canonical_name="Cleo Example", profession="economist")
    row(db, "person_aliases", alias_key="x|ada", alias=bad("alias"), platform="x", person_id=FULL)
    row(db, "person_aliases", alias_key="ada example", alias="Ada Example", person_id=FULL)
    row(db, "person_aliases", alias_key="example research", alias="Example Research", person_id=BARE)
    for n, (url, status) in enumerate(((f"javascript:{RAN}", "confirmed"), (f"data:text/html,<script>{RAN}</script>", "needs_review"), ("https://ada.example/", "confirmed"), ("//evil.example/x", "confirmed"))):
        row(db, "person_links", person_id=FULL, url=url, kind="website", platform="web", handle=bad("handle") if n == 0 else None, evidence=bad("evidence") if n < 2 else None, match_status=status)
    row(db, "sources", id="web:site:pages", platform="web", kind="site", title=bad("source"), url=f"javascript:{RAN}", person_id=FULL)
    row(db, "sources", id="web:site:bare", platform="web", kind="site", person_id=FULL)
    row(db, "person_skills", person_id=FULL, skill_name="rules", category="overview", title=bad("rulebook"), summary=bad("summary"), content_markdown=bad("markdown"), rules_json=[{"rule": bad("rule"), "card_ids": [1, 2]}], source_card_ids_json=[1], produced_by="x")
    row(db, "person_skills", person_id=FULL, skill_name="bare", category="overview", title="A second one", content_markdown="Wait.", rules_json=[], source_card_ids_json=[1], produced_by="x")

    # texts: one from an open reader, one that the browser has read, one of which nothing is known but its address
    record = {"platform": "web", "content_type": "article", "language": "en", "author": {"handle": "ada"}, "published_at": "2026-11-03"}
    content.add_content(db, {**record, "id": OPEN, "url": "https://pages.example/1", "title": "one", "fetch_method": "web", "segments": [{"seq": 0, "kind": "post", "locator": {"page": 3}, "text": bad("text about breakout with Ada Example and Ben Example")}]}, run)
    content.add_read(db, {**record, "id": READ, "url": "https://pages.example/2", "title": "Two", "fetch_method": "browser", "extra": {"browser": {"site": "invented", "steps_version": 0}},
                          "segments": [{"seq": 0, "kind": "post", "locator": {"start_sec": 65, "end_sec": 70}, "text": f"breakout: {HIDDEN}"}]}, run)
    row(db, "contents", id=EMPTY, platform="web", content_type="article")
    db.execute("UPDATE contents SET title = ?, url = ?, person_id = ?, source_id = 'web:site:pages' WHERE id = ?", (bad("title"), f"javascript:{RAN}", FULL, OPEN))
    for who, cid, status in ((FULL, OPEN, "confirmed"), (BARE, READ, "confirmed"), ("cleo-example", EMPTY, "needs_review")):
        row(db, "person_appearances", person_id=who, content_id=cid, role="guest", match_status=status, evidence=bad("byline"))

    # cards, with every kind of quote
    def card(n: int, **more: Any) -> int:
        return row(db, "knowledge_cards", **{"card_version": 1, "kind": "rule", "domain": "trading_strategy", "category": "trade_management", "subject": bad(f"subject {n}"), "claim": f"IF breakout THEN EXIT_PARTIAL UNLESS {bad('claim')}",
                                             "terms_json": ["breakout"], "evidence_level": "claimed", "transformer_version": "1", "produced_by": "x", "run_id": run, **more})

    def quote(card_id: int, cid: str, who: str | None, **more: Any) -> int:
        return row(db, "card_citations", **{"card_id": card_id, "content_id": cid, "segment_seq": 0, "person_id": who, "quote": bad("quote"), "run_id": run, "said_on": "2026-11-03", **more})

    one = card(1, conditions_json=[bad("condition")], action="EXIT_PARTIAL", horizon="swing_days", instruments_json=["equities"], invalidation=bad("invalidation"), notes=bad("notes"))
    two = card(2, conditions_json=[bad("condition")])
    three, four, alone = (card(n) for n in (3, 4, 5))  # without anything that may be missing
    first = quote(one, OPEN, FULL, locator_json={"page": 3}, speaker_role="guest", author_handle=bad("speaker"), evidence_level="backtested")
    quote(one, READ, BARE, quote=HIDDEN, locator_json={"start_sec": 65, "end_sec": 70}, stance="refines")
    quote(one, EMPTY, None, author_handle=bad("speaker"), quote_verified=0)
    quote(one, EMPTY, None, segment_seq=1, stance="disputes")
    back = quote(one, OPEN, "cleo-example", segment_seq=1)
    for n, who in ((two, BARE), (three, "cleo-example"), (four, FULL)):
        quote(n, OPEN, who)
    gone = quote(alone, OPEN, FULL)
    new = {"subject": "x", "claim": "x", "citation": {"content_id": OPEN, "segment_seq": 0, "quote": "x", "speaker": {"handle": "ada"}}}
    row(db, "dedup_decisions", fingerprint="1", new_card_json=new, candidate_ids_json=[], decision="new", result_card=one, rationale=bad("rationale"), produced_by="x", run_id=run)
    cards.change_quote(db, back, bad("taken back because"), run, live=False)
    cards.change_quote(db, gone, "it was satire", run, live=False)  # the card is suspended now
    row(db, "card_links", from_card=one, to_card=four, relation="refines", rationale=bad("link"))
    row(db, "card_links", from_card=four, to_card=two, relation="related")
    for other in (two, three, four):
        cards.link_cards(db, one, other, "contradicts", bad("contradiction"), run)
    numbers = [contradictions.between(db, one, other)[0]["id"] for other in (two, three, four)]
    contradictions.decide(db, numbers[1], "explained", bad("explained"), run, "agent", bad("when a"), bad("when b"))
    contradictions.decide(db, numbers[2], "withdrawn", bad("withdrawn"), run)

    # who is meant: one that waits, two that the owner has settled
    asked = [int(persons.match(db, run, given=[{"content_id": cid, "role": "guest", "name": "Ben Example", "platform": "x", "account_id": f"4{n}", "handle": f"ben_{n}", "affiliation": bad("employer")}])[0]["review_id"]) for n, cid in enumerate((OPEN, READ, OPEN))]
    persons.decide(db, asked[0], "same", "it is them", "", person=BARE, by="owner")
    persons.decide(db, asked[1], "not-same", "it is not them", "", person=BARE, by="owner")
    persons.decide(db, asked[2], "owner", bad("I cannot tell"), "", run_id=run)
    # one with everything that a question can have, and what an agent proposes to it
    full = int(persons.match(db, run, given=[{"content_id": OPEN, "role": "guest", "name": "Ada Example", "affiliation": bad("firm"), "registry": {"orcid": "0000-0001-5109-3700"}}])[0]["review_id"])
    persons.decide(db, full, "same", bad("the same firm"), "with Ada Example", person=FULL, ground="detail", run_id=run)

    group = int(persons.match(db, run, given=[{"content_id": OPEN, "role": "guest", "name": "Example Research"}])[0]["review_id"])  # with a reason why it is asked
    persons.decide(db, group, "owner", "a firm or a person", "", run_id=run)

    # and one about a page, which an agent takes for theirs
    persons.link_add(db, {"person_id": BARE, "url": "https://ben.example/about", "kind": "website", "match_status": "confirmed", "evidence": bad("evidence"), "quote": "Ben Example", "quote_in": OPEN, "ground": "detail"}, run)

    # what the agents do
    row(db, "agent_runs", skill="bare")
    row(db, "agent_runs", skill="test", goal="it failed", harness="manual", model="m", finished_at="2026-12-01T10:00:00Z", outcome="failed", stats_json={"cards": 3}, errors_json=[bad("error")])
    row(db, "knowledge_gaps", query=bad("gap"), verdict="no_answer", asked_count=3)
    row(db, "knowledge_gaps", query="a second one", verdict="conflicting", status="exploring")
    row(db, "explore_queue", target=f"javascript:{RAN}", target_kind="url", platform="web", origin="user", reason=bad("reason"), not_before="2026-12-30T00:00:00Z", last_error=bad("queue error"), status="deferred")
    row(db, "explore_queue", target="a second one", target_kind="query", origin="user")
    row(db, "agent_sessions", run_id=run, kind="read", site="invented", task=bad("task"), program="claude", program_version="1", model="m", prompt_version="1", started_at="2026-12-01T10:00:00Z", finished_at="2026-12-01T10:05:00Z", result="found", stopped="BUDGET", items=2, calls=9, blocked=1)
    row(db, "agent_sessions", kind="cards", program="claude", program_version="1", model="m", prompt_version="1", started_at="2026-12-01T10:00:00Z")

    # the instructions and how good their cards are: two cards that wait for the owner, one with everything and one with nothing that may be missing, and one they have judged
    now = utc_now()
    for version, state in (("aaaaaaaaaaa1", "retired"), (USED, "active")):
        row(db, "skill_versions", skill="fsh-cards", version=version, state=state, pages_json={"cards.md": version}, since=now, why=bad("why"), by="owner")
    sample = row(db, "samples", skill="fsh-cards", version=USED, why="days", among=3, upto=0, drawn_at=now)
    says = {"conditions": [bad("condition")], "numbers": {bad("number"): bad("value"), "share": 0.25}, "invalidation": bad("invalidation")}
    for number, card_id, cid, speaker, more in ((FULL_CARD, two, OPEN, {"person_id": FULL}, says), (BARE_CARD, three, EMPTY, {}, {}), (7000003, four, OPEN, {"handle": bad("speaker")}, {})):
        made = {"subject": bad(f"sample {number}"), "claim": bad("claim"), **more, "citation": {"content_id": cid, "segment_seq": 0, "quote": bad("quote"), "speaker": speaker}}
        decision = row(db, "dedup_decisions", fingerprint=str(number), new_card_json=made, candidate_ids_json=[], decision="new", result_card=card_id, rationale="read it", produced_by="x", run_id=run, transformer_version=USED)
        row(db, "sample_cards", number=number, sample_id=sample, decision_id=decision, for_owner=1)
    row(db, "sample_answers", number=FULL_CARD, by="agent", answer="wrong", cause="person", skill_version="x", run_id=run, created_at=now)  # which nobody is told before the owner has judged it
    row(db, "sample_answers", number=7000003, by="owner", answer="right", seconds=60, run_id=run, created_at=now)
    row(db, "source_pauses", source_id="web:site:pages", texts=20, paused_at=now)
    db.close()
    return {"samples": [FULL_CARD, BARE_CARD], "card": one, "suspended": alone, "quote": first, "contradictions": numbers, "question": full, "person": FULL, "bare": BARE, "read": READ}
