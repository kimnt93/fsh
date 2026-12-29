"""The commands whose answers were recorded with the code of 1ee432cd, before `kb_cli.py` was split (FSH-02), and the way to replay them.

A scenario is a list of commands that run one after the other as processes of their own in a new folder with a copy of the old database
(`tests/fixtures/old_home/`); scenarios do not depend on each other. All names, texts and addresses are invented. The answers were
written by

    python -m tests.integration.kb_cases <the fsh command of 1ee432cd>

and are never written again from newer code: a difference is a bug or a wanted change that the test names. The scenario `review` is newer (FSH-08):
its answers were read one by one when they were recorded. So were those of the commands that merge people (FSH-09), and the answers that changed
when an agent's answer became a proposal (FSH-23), when an agent could remove no tie any more (FSH-25), and the help since an agent makes no
second record for somebody known (FSH-26). The dashboard (FSH-17, FSH-18) added fields to `card get`, `person get`, `person list`,
`review list --type contradiction` and the hits of `search`, the flags at the end of `support` and `review`, and `--blind` and `--by owner`: without these fields each old
answer is still the same. Migrations 016 (FSH-19) and 019 (FSH-27) added their names to the lists of migrations, and nothing else.
A quote corrected to `backtested` raises its card in four answers of `support`, and `audit` counts the cards that stand too low (FSH-37).
Since FSH-14 they are the answers of a person, because an agent outside a session is told less. Migration 020 added its name to the lists, a card and its quotes
say which version of the instructions made them (`by-hand` without a session), and two hints name the new place of a page. Migration 021 (FSH-15) added its name to the lists, and the count of those that an old store lacks is one higher.
Migration 022 (FSH-16) did the same, and `review list` knows the type `sample`."""

from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple

from tests import stores

ROOT = Path(__file__).resolve().parents[2]
ANSWERS = Path(__file__).parent / "kb_answers"
LONG = "Position sizing is the heart of risk management and every careful trader must master it. " * 8
VIDEO = "youtube:abc123def45"
WHO = "example-swing-trader"


class Case(NamedTuple):
    argv: list[str]
    files: dict[str, Any] = {}  # written before the command starts; text as it is, anything else as JSON
    stdin: str | None = None
    env: dict[str, str] = {}


def c(line: str, *more: str, stdin: Any = None, env: dict[str, str] | None = None, **files: Any) -> Case:
    """`line` is split at spaces, `more` are arguments that hold spaces, `files` become `<name>.json` in the folder of the scenario."""
    return Case([*line.split(), *more], {f"{k}.json": v for k, v in files.items()}, stdin if stdin is None or isinstance(stdin, str) else json.dumps(stdin), env or {})


def card(**over: Any) -> dict[str, Any]:
    return {"card_version": 1, "kind": "rule", "domain": "trading_strategy", "category": "trade_management",
            "subject": "trail the rest of a breakout position with the ten day average",
            "claim": "IF breakout position THEN EXIT remainder UNTIL first tf_daily close below ma_10",
            "conditions": ["position entered on breakout"], "action": "EXIT", "horizon": "swing_weeks", "instruments": ["equities"], "regime": [],
            "terms": ["breakout", "trailing_stop", "ma_10", "tf_daily"], "aliases": ["trail with the 10-day"], "entities": [], "numbers": {},
            "evidence_level": "claimed", "invalidation": None, "notes": None,
            "citation": {"content_id": VIDEO, "segment_seq": 1, "quote": "the rest I just trail with the 10-day",
                         "speaker": {"person_id": WHO, "handle": None, "role": "owner", "confidence": 0.95}}, **over}


def decision(new_card: dict[str, Any], **over: Any) -> dict[str, Any]:
    return {"new_card": new_card, "candidate_ids": [1], "decision": "new", "rationale": "invented for this test", **over}


def record(cid: str = "reddit:aaa111", **over: Any) -> dict[str, Any]:
    return {"id": cid, "platform": "reddit", "content_type": "post", "title": "Sizing after losses", "url": "https://www.reddit.com/r/example/comments/aaa111/x/",
            "author": {"handle": "u/example"}, "published_at": "2025-03-04T05:06:07Z", "fetched_at": "2025-03-05T00:00:00Z", "fetch_method": "reddit-json", "language": "en",
            "source": {"id": "reddit:subreddit:example", "kind": "group", "title": "r/example"},
            "segments": [{"seq": 0, "kind": "post", "locator": {"comment_id": "t3_a"}, "author": {"handle": "u/example"}, "text": "After three losses I cut my size in half."},
                         {"seq": 1, "kind": "comment", "locator": {"comment_id": "t1_b"}, "author": {"handle": "u/other"}, "text": "Snowballing losses come from overtrading."}], **over}


SECOND = card()
AVOID = card(subject="never hold a losing breakout position overnight", claim="IF breakout position AND loss at close THEN EXIT all", action="EXIT", aliases=["no overnight losers"],
             terms=["breakout"], conditions=["position is at a loss at the close"],
             citation={"content_id": VIDEO, "segment_seq": 1, "quote": "if it closes below the 10 I'm out", "speaker": {"person_id": None, "handle": "u/x", "role": "guest", "confidence": 0.5}})
QUERY_CARD = {"intent": "find_rules", "question": "How do traders sell a breakout?", "subject": "partial profit after breakout", "terms": ["breakout", "partial_profit"], "aliases": ["sell a third"]}
RULEBOOK = {"person_id": WHO, "skill_name": "trade-management", "category": "trade_management", "title": "Trade management", "summary": "Sell a part, trail the rest.",
            "content_markdown": "# Trade management\n\nSell a third after some days [1].", "rules": [{"rule": "Sell a third after 3-5 days", "card_ids": [1]}]}
PERSON = {"id": "example-economist", "canonical_name": "Example Economist", "profession": "economist", "bio": "Writes about inflation.", "aliases": [{"alias": "@example_econ", "platform": "x"}]}
START = c("run start --skill demo --goal g --harness manual --model none")

SCENARIOS: dict[str, list[Case]] = {
    "database": [
        c("stats"), c("audit"), c("audit --limit 1"), c("card get 1"), c("graph card:1"), c("timeline card:1"), c("search breakout"), c("doctor"), c("schema"), c("schema --table persons"), c("schema --table nosuch"),
        c("taxonomy"), c("taxonomy --entity people"), c("taxonomy --entity nosuch"),
        c("query --sql", "SELECT id, canonical_name FROM persons"), c("query --limit 1 --sql", "SELECT term FROM vocabulary ORDER BY term"),
        c("query --sql", "DELETE FROM persons"), c("query --sql", "SELECT 1; SELECT 2"), c("query --sql", "SELECT nosuch FROM persons"), c("query"), c("query --sql", ""),
        c("query --sql", "SELECT vector FROM embeddings"), c("query --sql", "WITH a AS (SELECT 1 AS n) SELECT n FROM a"),
        c("migrate --dry-run"), c("migrate"), c("init"), c("doctor --repair-fts"), c("prune --dry-run"), c("prune"), c("backup --to data/backups/one.db"), c("backup"),
        c("stats --format text"), c("run list --format=text --limit 1")],
    "new": [
        c("init --db {dir}/new/k.db"), c("stats --db {dir}/new/k.db"), c("init", env={"FSH_DB": "{dir}/named.db"}), c("vocab lookup breakout --limit 2", env={"FSH_DB": "{dir}/named.db"}),
        c("stats", env={"KNOWLEDGE_DB_PATH": "{dir}/named.db"}), c("person list", env={"FSH_HOME": "{dir}/empty"}), c("person list --db {dir}/missing.db"),
        c("init", env={"FSH_HOME": "{dir}/empty"}), c("doctor", env={"FSH_HOME": "{dir}/empty"}), c("query --sql", "SELECT COUNT(*) AS n FROM persons", env={"FSH_HOME": "{dir}/nothing"}),
        c("query --db {dir}/named.db --sql", "SELECT COUNT(*) AS n FROM persons"), c("schema --db {dir}/named.db --table persons")],
    "old schema": [
        c("stats --db {dir}/v1.db"), c("doctor --db {dir}/v1.db"), c("doctor --repair-fts --db {dir}/v1.db"), c("card get 1 --db {dir}/v1.db"), c("migrate --dry-run --db {dir}/v1.db"),
        c("query --sql", "SELECT COUNT(*) AS n FROM sqlite_master WHERE 1 = 0", env={"FSH_DB": "{dir}/v1.db"}), c("migrate --db {dir}/v1.db"), c("stats --db {dir}/v1.db"),
        c("stats --db {dir}/broken.db", broken="no database"), c("stats --db {dir}/broken.json")],
    "run": [
        START, c("run start"), c("run list"), c("run list --skill demo --limit 1"), c("run list --since 7d --skill demo --limit 1"), c("run list --since 2999-01-01"),
        c("run end --outcome success"), c("run end --run 5 --outcome nosuch"), c("run end --run 5 --outcome success --stats {bad"), c("run end --run 99 --outcome success"),
        c("run end --run 5 --outcome partial", "--stats", '{"cards": 1}', "--errors", '["one"]'), c("run end --outcome success", env={"FSH_RUN_ID": "5"}),
        c("lesson add --skill demo --kind other --observation text"), c("lesson add --run 5 --skill demo --kind other --evidence e --proposal p --observation", "it was slow"),
        c("lesson add --run 5 --skill demo --kind nosuch --observation text"), c("lesson list"), c("lesson list --status applied --skill demo --limit 3"),
        c("lesson update 1 --run 5 --status applied --ref abc"), c("lesson update 9 --run 5 --status applied"), c("lesson update 1 --status applied"),
        c("feedback add --target-type card --target-id 1 --rating 1 --comment good"), c("feedback add --target-type card --target-id 1 --rating 5"), c("feedback add --target-type card --target-id 1 --rating -1"),
        c("feedback list"), c("feedback list --status handled --limit 2"), c("feedback handle 1 --run 5"), c("feedback handle 9 --run 5"), c("feedback handle 1")],
    "source": [
        START, c("source upsert --run 5 --file s.json", s={"id": "reddit:subreddit:example", "platform": "reddit", "kind": "group", "title": "r/example", "url": "https://www.reddit.com/r/example"}),
        c("source upsert --run 5 --file s.json", s=[{"id": "rss:feed:0123456789ab", "platform": "rss", "kind": "feed", "title": "Feed", "person_id": WHO}]), c("source upsert --file s.json", s={}),
        c("source upsert --run 5 --file s.json", s={"id": "x"}), c("source upsert --run 5 --file nosuch.json"), c("source upsert --run 5"),
        c("source get reddit:subreddit:example"), c("source get nosuch"), c("source list"), c("source list --platform reddit --no-person"), c("source list --person example-swing-trader --kind feed"),
        c("source list --search example --medium social --status active --limit 1"), c("source cursor reddit:subreddit:example --set t3_x --run 5"), c("source cursor nosuch --set t3_x --run 5"),
        c("source cursor reddit:subreddit:example --set t3_x")],
    "content": [
        START, c("content add --run 5 --file r.json", r=record()), c("content add --run 5 --file -", stdin=record()), c("content add --run 5 --file -", stdin="{no json"), c("content add --run 5 --file -", stdin=""),
        c("content add --run 5 --file r.json", r=[record("reddit:bbb222", segments=[{"seq": 0, "kind": "post", "locator": {"comment_id": "b"}, "text": LONG}]),
                                                  record("reddit:ccc333", segments=[{"seq": 0, "kind": "post", "locator": {"comment_id": "c"}, "text": LONG}]), record("reddit:ddd444", segments=[])]),
        c("content add --run 5 --file r.json", r={}), c("content add --file r.json", r=record()), c("content add --run 5 --file nosuch.json"),
        c("content get reddit:aaa111"), c("content get reddit:aaa111 --meta-only"), c("content get nosuch:1"), c("content get"),
        c("content view youtube:abc123def45"), c("content view youtube:abc123def45 --from-seq 1 --to-seq 1"), c("content view nosuch:1"), c("content chunks youtube:abc123def45 --max-chars 100 --overlap 1"), c("content chunks nosuch:1"),
        c("content list"), c("content list --status metadata_only"), c("content list --platform youtube --provenance fetched --type video --medium video --limit 5"), c("content list --person example-swing-trader"),
        c("content list --source reddit:subreddit:example --search Sizing"), c("content claim reddit:aaa111 --run 5"), c("content claim reddit:aaa111"), c("content claim reddit:ddd444 --run 5"),
        c("content done reddit:aaa111 --upto-seq 0 --cards 1 --run 5"), c("content done reddit:aaa111 --upto-seq 1 --cards 0 --transformer kt-1.0 --run 5"), c("content done reddit:aaa111 --upto-seq 9 --cards 0 --run 5"),
        c("content claim reddit:aaa111 --run 5"), c("content claim reddit:aaa111 --reprocess --run 5"), c("content claim reddit:bbb222 --run 5"), c("content fail reddit:bbb222 --error unreadable --run 5"), c("content fail nosuch:1 --error x --run 5"),
        c("content link-duplicate reddit:ddd444 --of reddit:aaa111 --run 5"), c("content link-duplicate reddit:ddd444 --of nosuch:1 --run 5"), c("content search snowballing"),
        c("content search", "sell a third", "--platform", "youtube", "--person", WHO, "--limit", "1"), c("content search losses --content reddit:aaa111"), c("content search", "!!! ???"), c("content nosuch"), c("content")],
    "vocab": [
        START, c("vocab lookup breakout"), c("vocab lookup --limit 1", "break out"), c("vocab lookup zzzz"), c("vocab list"), c("vocab list --facet indicator"),
        c("vocab add --run 5 --file v.json", v=[{"term": "pullback", "label": "pullback", "facet": "pattern", "aliases": ["dip"]}, {"term": "deep_pullback", "label": "deep pullback", "facet": "pattern", "broader": "pullback"}]),
        c("vocab add --run 5 --file v.json", v={"term": "Bad Term", "label": "", "facet": "nosuch"}), c("vocab add --file v.json", v=[]), c("vocab update pullback --run 5 --file v.json", v={"aliases_add": ["retrace"]}),
        c("vocab update nosuch --run 5 --file v.json", v={}), c("vocab update pullback --run 5 --file v.json", v={"nosuch": 1}), c("vocab merge --from deep_pullback --into pullback --run 5"),
        c("vocab merge --from deep_pullback --into pullback --run 5"), c("vocab merge --from pullback --into nosuch --run 5"), c("vocab lookup", "deep pullback"), c("vocab export --out {dir}/v-out.json"), c("vocab export")],
    "card": [
        START, c("card validate --file k.json", k=SECOND), c("card validate --file k.json", k=[SECOND, card(claim="sell it", terms=["nosuch_term"], kind="nosuch")]), c("card validate --file -", stdin=[AVOID]),
        c("card validate --legacy --file k.json", k=card(citation={**SECOND["citation"], "segment_seq": None})), c("card validate --file nosuch.json"),
        c("card candidates --file k.json", k=[SECOND, AVOID]), c("card candidates --index 1 --limit 1 --run 5 --file k.json", k=[SECOND, AVOID]),
        c("card commit --run 5 --file d.json", d=[decision(SECOND), decision(AVOID, candidate_ids=[1, 2])]), c("card commit --file d.json", d=[]), c("card commit --run 5 --file d.json", d=[decision(SECOND)]),
        c("card commit --run 5 --legacy --file d.json", d=[decision(card(claim="sell it")), {"decision": "nosuch"}]),
        c("card commit --run 5 --file d.json", d=[decision(card(subject="sell a third some days after a breakout", action="EXIT_PARTIAL", claim="IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/3 of position",
                                                             citation={**SECOND["citation"], "segment_seq": 0, "quote": "I sell a third, a quarter maybe"}), decision="refines", target_card_id=1)]),
        c("card get 1"), c("card get 1 --citations --links --history"), c("card get 2 --citations"), c("card get 99"), c("card get x"),
        c("card list"), c("card list --person example-swing-trader --category trade_management --status any --limit 2 --newest"), c("card list --kind rule --domain trading_strategy --evidence claimed --horizon swing_weeks --action EXIT"),
        c("card list --since 2999-01-01"), c("card list --status nosuch"),
        c("card search --text breakout"), c("card search --mode lexical --limit 2 --text", "trail the rest"), c("card search --mode semantic --text", "partial profit"), c("card search --mode hybrid --text breakout"),
        c("card search --query-card q.json", q=QUERY_CARD), c("card search --query-card -", stdin=QUERY_CARD), c("card search --query-card q.json", q={"subject": 1}), c("card search"),
        c("card update 2 --run 5 --reason better --file u.json", u={"notes_append": "checked", "aliases_add": ["let the rest run"]}), c("card update 2 --run 5 --reason better --file u.json", u={"status": "retired"}), c("card update 99 --run 5 --reason x --file u.json", u={}),
        c("card link --from 1 --to 2 --relation contradicts --reason why --run 5"), c("card link --from 1 --to 1 --reason why --run 5"), c("card link --from 1 --to 2 --reason why"),
        c("card unlink --from 1 --to 2 --relation contradicts --reason why --run 5"), c("card unlink --from 1 --to 2 --relation contradicts --reason why --run 5"),
        c("card merge --from 2 --into 1 --reason same --run 5"), c("card merge --from 2 --into 1 --reason same --run 5"), c("card retire 3 --reason old --run 5"), c("card retire 99 --reason old --run 5"),
        c("card get 1 --history"), c("card undo --history-id 1 --run 5"), c("card undo --history-id 99 --run 5"),
        c("citation attribute 1 --person example-swing-trader --role guest --confidence 0.8 --run 5"), c("citation attribute 99 --person example-swing-trader --role guest --confidence 0.8 --run 5"), c("citation attribute 1"),
        c("decision list"), c("decision list --reviewed none --since 2025-01-01 --limit 1"), c("decision review 1 --verdict agreed --note fine --run 5"), c("decision review 99 --verdict agreed --run 5"), c("decision review 1 --verdict agreed")],
    "support": [
        START, c("card commit --run 5 --file d.json", d=[decision(SECOND), decision(AVOID, candidate_ids=[1, 2])]), c("card get 1 --why"), c("card get 2 --as-of 2020-01-01"), c("card get 2 --as-of 2999-01-01"), c("card get 2 --as-of March"),
        c("card quote 2 --evidence backtested --reason", "the text shows the test", "--run", "5"), c("card quote 2 --stance disputes --reason", "it warns of this", "--run", "5"), c("card quote 2 --stance supports --reason", "read again", "--run", "5"),
        c("card quote 2 --withdraw --reason", "it is about another trade", "--run", "5"), c("card get 2"), c("card quote 2 --withdraw --reason", "it is about another trade", "--run", "5"), c("card list"), c("audit"),
        c("card quote 2 --restore --reason", "it was right", "--run", "5"), c("card get 2 --why --history"), c("card quote 2 --run 5 --reason nothing"), c("card quote 99 --withdraw --reason", "not there", "--run", "5"), c("card quote 2 --withdraw --reason", "no run"),
        c("card link --from 1 --to 2 --relation contradicts --run 5 --reason", "one holds, one sells"), c("card get 1 --links"), c("review list --type contradiction"), c("review list --type contradiction --status owner"),
        c("card merge --from 2 --into 1 --run 5 --reason", "the same"),
        c("review decide 1 --type contradiction --as explained --run 5 --reason", "two moments", "--when-a", "in the first week"), c("review decide 1 --type contradiction --as explained --run 5 --reason", "two moments", "--when-a", "in the first week", "--when-b", "after the first week"),
        c("card get 1"), c("review decide 1 --type contradiction --as withdrawn --run 5 --reason", "no contradiction"), c("review decide 1 --type contradiction --as open --run 5 --reason", "the first week changes nothing"),
        c("review decide 1 --type contradiction --as withdrawn --run 5 --reason", "no contradiction"), c("review decide 1 --type contradiction --as same --run 5 --reason", "no contradiction"), c("review decide 9 --type contradiction --as withdrawn --run 5 --reason", "no contradiction"),
        c("review decide 1 --type contradiction --as open --reason", "no run"), c("review list --type contradiction --status any"), c("review list --type contradiction --limit 1 --after 1"), c("card candidates --file k.json", k=SECOND),
        c("card get 1 --links --why"), c("review list --type contradiction --status any --card 1"), c("review list --type contradiction --card 3"), c("review list --type contradiction --card 99"), c("review list --type person --card 1"),
        c("stats --support"), c("person cards example-swing-trader --short"), c("person cards example-swing-trader --short --category risk_and_sizing"), c("person cards nosuch --short")],
    "graph": [
        START, c("card commit --run 5 --file d.json", d=[decision(SECOND), decision(AVOID, candidate_ids=[1, 2])]), c("card link --from 1 --to 2 --relation contradicts --run 5 --reason", "one holds, one sells"),
        c("graph card:1"), c("graph card:1 --depth 2"), c("graph card:1 --depth 2 --limit 3"), c("graph person:example-swing-trader --depth 2"), c("graph term:breakout"), c("graph content:youtube:abc123def45"),
        c("graph card:1 --from 2999-01-01"), c("graph card:1 --from 2020-01-01 --to 2020-12-31"), c("graph card:1 --to March"), c("graph card:1 --from 2021-01-01 --to 2020-01-01"), c("graph card:1 --limit 501"), c("graph card:1 --depth 3"),
        c("graph card:99"), c("graph person:nobody"), c("graph term:nosuch"), c("graph source:1"), c("graph"),
        c("timeline card:1"), c("timeline card:2"), c("timeline person:example-swing-trader"), c("timeline term:breakout"), c("timeline content:youtube:abc123def45"), c("timeline card:99"), c("timeline 1"), c("timeline"),
        c("card merge --from 3 --into 1 --run 5 --reason", "the same"), c("graph card:3"), c("card retire 2 --reason old --run 5"), c("graph card:2"), c("graph card:1")],
    "review": [
        START, c("person upsert --run 5 --file p.json", p=[{"id": "ada-example", "canonical_name": "Ada Example", "affiliation": "Fabrikam", "aliases": [{"alias": "@ada", "platform": "x"}]}, {"id": "ada-example", "canonical_name": "Ada Example"}]),
        c("person upsert --run 5 --file p.json", p={"id": "ada-example", "canonical_name": "Ada Example"}), c("person upsert --update --run 5 --file p.json", p={"id": "ada-example", "canonical_name": "Ada Example", "bio": "Economist", "external_ids": {"orcid": "0099-0000-0000-0011"}}),
        c("person upsert --run 5 --file p.json", p={"id": "somebody", "canonical_name": "A. Example", "aliases": [{"alias": "ADA", "platform": "twitter"}]}),
        c("person match --run 5 --file m.json", m=[{"content_id": VIDEO, "role": "guest", "name": "Example, Ada", "affiliation": "Fabrikam Inc."}, {"content_id": VIDEO, "role": "host", "name": "Ben Sample", "platform": "x", "account_id": "7"},
                                                    {"content_id": VIDEO, "role": "guest", "platform": "x", "handle": "Ada"}, {"content_id": VIDEO, "role": "author", "name": "Fabrikam Capital"}]),
        c("person match --create --run 5 --content youtube:abc123def45"), c("person match --run 5"), c("person match --run 5 --file m.json", m=[{"content_id": VIDEO, "role": "nosuch"}]), c("person match --content youtube:abc123def45"),
        c("review list --type person"), c("review list --limit 1 --after 1"), c("review list --status owner"), c("review list --limit 0"), c("review list --type text"), c("review list --type sample"),
        c("review decide 3 --as same --person ada-example --run 5 --ground detail --reason name", "--quote", "not in the question"), c("review decide 3 --as same --person ada-example --ground detail --reason name --quote Fabrikam"),
        c("review decide 3 --as not-same --person ada-example-2 --run 5 --ground name --reason", "no employer is known", "--quote", "Fabrikam Inc."), c("review decide 3 --as same --person ada-example --run 5 --reason name --quote Fabrikam"),
        c("review decide 3 --as same --person ada-example --run 5 --ground company --reason name --quote Fabrikam"),
        c("review decide 3 --as same --person ada-example --run 5 --ground detail --reason", "name and employer", "--quote", "Fabrikam Inc."), c("review decide 3 --as same --person ada-example --run 5 --ground detail --reason", "name and employer", "--quote", "Fabrikam Inc."),
        c("review decide 3 --as new --run 5 --ground name --reason other --quote Fabrikam"), c("review decide 3 --as reopen --run 5 --reason", "it was wrong"), c("review decide 99 --as no-person --run 5 --ground company --reason x --quote x"),
        c("review decide --run 5 --file d.json", d=[{"id": 4, "as": "no-person", "ground": "company", "reason": "a company", "quote": "Fabrikam Capital"}, {"id": 99, "as": "owner", "reason": "nobody knows"}]), c("review decide 4 --as owner --run 5 --reason", "nobody knows"),
        c("person match --run 5 --file m.json", m=[{"content_id": VIDEO, "role": "guest", "name": "Ada B. Example"}]), c("review decide 5 --as new --run 5 --ground name --reason", "another middle initial", "--quote", "Ada B. Example"),
        c("review decide 2 --as same --person ada-example --run 5 --ground id --reason", "their page names it", "--quote", "0099-0000-0000-0011"), c("person get ada-example"),
        c("review decide --run 5 --file d.json", d=[{"id": "4"}]), c("review decide --run 5"), c("review list --status owner"),
        c("review list"), c("review list --status settled"),
        c("review list --person ada-example --status any"), c("review list --type person --person ada-example --limit 1"), c("review list --person nosuch"), c("review list --type contradiction --person ada-example")],
    "person": [
        START, c("person candidates --name", "Example Swing Trader"), c("person candidates --handle @example --platform x --context trading --content youtube:abc123def45"), c("person candidates"),
        c("person upsert --run 5 --file p.json", p=PERSON), c("person upsert --run 5 --file p.json", p=[{"id": "example-author", "canonical_name": "Example Author"}]), c("person upsert --run 5 --file p.json", p={"id": "No"}), c("person upsert --file p.json", p=PERSON),
        c("person alias add --run 5 --person example-author --platform x --alias @example_author"), c("person alias add --person example-author --alias a"), c("person alias remove --run 5 --person example-author --platform x --alias @example_author"),
        c("person alias remove --run 5 --person example-author --alias nosuch"), c("person alias"), c("person alias nosuch"),
        c("person link add --run 5 --person example-economist --file l.json", l=[{"url": "https://example.org/", "kind": "website", "evidence": "names itself there", "confidence": 0.9}, {"url": "https://x.com/example_econ", "kind": "social", "platform": "x", "handle": "example_econ", "match_status": "rejected", "evidence": "another person"}]),
        c("person link add --run 5 --file l.json", l={"url": "https://example.org/"}), c("person link list --person example-economist"), c("person link list --person example-economist --all"),
        c("person link remove --run 5 --person example-economist --url https://x.com/example_econ"), c("person link remove --run 5 --person example-economist --url https://example.net/"),
        c("person appearance add --run 5 --file a.json", a={"person_id": "example-economist", "content_id": VIDEO, "role": "guest", "match_confidence": 0.5, "evidence": "named in the title"}), c("person appearance add --run 5 --file a.json", a=[{"role": "nosuch"}]),
        c("person appearance list --person example-economist"), c("person appearance list --person nosuch --limit 1"), c("person list --needs-review"), c("person appearance remove 2 --run 5"), c("person appearance remove 99 --run 5"),
        c("person get example-economist"), c("person get nosuch"), c("person list"), c("person list --profession economist --search inflation --sort name"), c("person list --class economist --no-cards --no-sources --missing links --sort recent --limit 1"), c("person list --missing nosuch"),
        c("person classes"), c("person coverage example-swing-trader"), c("person coverage nosuch"), c("person cards example-swing-trader"), c("person cards example-swing-trader --category risk_and_sizing"), c("person cards nosuch"),
        c("person avatar add --run 5 --person example-author --file {dir}/a.png --primary --platform x"), c("person avatar add --run 5 --person example-author"), c("person avatar add --run 5 --person example-author --file nosuch.png --kind photo"),
        c("person avatar list --person example-author"), c("person avatar fetch --person nosuch --run 5"), c("person avatar fetch --person example-author"),
        c("person merge --from example-author --into example-economist --run 5"), c("person merge --from example-author --into example-author --run 5"), c("person merge --undo 1 --run 5"), c("person merge --undo 1 --from example-author --run 5"), c("person merges"), c("person merges --person nosuch --limit 0"), c("person remove example-swing-trader --reason x --run 5"), c("person remove example-economist --reason x --run 5"), c("person remove example-economist --reason x"),
        c("person upsert --run 5 --file p.json", p={"id": "by-mistake", "canonical_name": "By Mistake"}), c("person remove by-mistake --reason mistake --run 5")],
    "rulebook": [
        START, c("skill list"), c("skill get example-swing-trader"), c("skill get example-swing-trader --render markdown"), c("skill upsert --run 5 --file k.json", k=RULEBOOK), c("skill upsert --run 5 --file k.json", k=[RULEBOOK]), c("skill upsert --run 5 --file k.json", k={}),
        c("skill upsert --file k.json", k=RULEBOOK), c("skill list --person example-swing-trader"), c("skill get example-swing-trader --skill-name trade-management --category trade_management"), c("skill get example-swing-trader --render markdown"),
        c("skill get example-swing-trader --render html"), c("search", "trade management", "--types", "skills")],
    "queue": [
        START, c("queue list"), c("queue add --run 5 --target https://example.org/a --target-kind url --platform web --origin user --origin-ref r --reason why --priority 0.7"), c("queue add --run 5 --target https://example.org/a --target-kind url --platform web --origin user"),
        c("queue add --run 5 --file q.json", q=[{"target": "size after losses", "target_kind": "query", "origin": "gap", "action": "search"}]), c("queue add --run 5 --file q.json", q={"target": "x"}), c("queue add --run 5"), c("queue add --target x"),
        c("queue next --limit 2 --platform web --run 5"), c("queue next --run 5"), c("queue update 2 --status done --run 5"), c("queue update 3 --status deferred --retry-after 60 --error later --run 5"), c("queue update 99 --status done --run 5"), c("queue update 2 --status nosuch --run 5"),
        c("queue list --status done --limit 1"), c("queue remove 2 --run 5"), c("queue remove 2 --run 5"), c("queue remove 1"),
        c("gap add --run 5 --verdict weak_answer --query", "How do traders size after losses?"), c("gap add --run 5 --verdict no_answer --query-card q.json --query", "how do traders size after losses", q=QUERY_CARD), c("gap add --verdict no_answer --query x"), c("gap add --run 5 --verdict nosuch --query x"),
        c("gap list"), c("gap list --status any --limit 1"), c("gap update 1 --status filled --run 5"), c("gap update 1 --status filled --filled-by 1 --run 5"), c("gap update 99 --status exploring --run 5"), c("gap update 1 --status open"), c("gap update 1 --status filled --filled-by a --run 5"),
        c("history pending"), c("history pending --limit 1"), c("history mark https://example.org/a --triage queued --run 5"), c("history mark https://example.org/a --triage queued"), c("history mark --triage nosuch --run 5 a")],
    "words and meaning": [
        START, c("search breakout"), c("search --mode lexical breakout"), c("search --mode semantic breakout"), c("search --mode hybrid --types cards,contents --limit 2", "sell a third"), c("search --types nosuch x"), c("search --mode nosuch x"), c("search", ""), c("search"),
        c("search breakout --kind rule --category trade_management --domain trading_strategy --horizon swing_weeks --evidence-min claimed --person example-swing-trader --instrument equities --min-persons 1"),
        c("search trail --types contents --platform youtube --platform reddit --content-type video --since 2020-01-01 --language en --status new"), c("search zzzz"),
        c("embed status"), c("embed query --text breakout"), c("embed query --kinds card,person --limit 1 --text", "swing trader"), c("embed sync --kinds card,person,skill,segment"), c("embed sync --kinds nosuch"), c("embed sync --limit 1"), c("embed query"),
        c("translate detect-pending"), c("translate detect-pending --by-source --limit 1"), c("translate set-language --run 5 --file l.json", l=[{"content_id": VIDEO, "language": "vi"}]), c("translate set-language --run 5 --file l.json", l={"content_id": "nosuch"}), c("translate set-language --file l.json", l=[]),
        c("translate pending"), c("translate pending --content youtube:abc123def45 --limit 1"), c("translate put --run 5 --file t.json", t=[{"content_id": VIDEO, "seq": 0, "source_lang": "vi", "text_en": "I sell a third after some days."}]), c("translate put --run 5 --file t.json", t={"content_id": VIDEO, "seq": 9}), c("translate put --file t.json", t=[]),
        c("translate get youtube:abc123def45"), c("translate get youtube:abc123def45 --seq 1"), c("embed sync --kinds segment"), c("search --types contents --mode semantic", "sell a third"),
        c("seen check youtube:abc123def45 reddit:zzz999"), c("seen check"), c("seen mark --run 5 --key reddit:zzz999 --status skipped --platform reddit --note", "off topic", "--url", "https://example.org/z", "--title", "Z"), c("seen mark --key a --status skipped"), c("seen mark --run 5 --key a --status nosuch"),
        c("seen list"), c("seen list --platform reddit --status skipped --source s --limit 1"), c("seen stats"), c("seen check reddit:zzz999")],
    "words only": [  # nothing is embedded yet, as in a new database
        c("search breakout"), c("search --mode lexical breakout"), c("search --mode hybrid breakout"), c("card search --text breakout"), c("card search --mode semantic --text breakout"), c("card candidates --file k.json", k=SECOND),
        c("embed status"), c("embed query --text breakout"), c("search breakout --ui", env={"COLUMNS": "200"})],
    "for people": [  # --ui, wide enough that no time is cut
        c(line, *more, "--ui", env={"COLUMNS": "200"}) for line, *more in (
            ("stats",), ("card get 1 --citations --links",), ("card get 99",), ("card list",), ("card search --text breakout",), ("search breakout",), ("person get example-swing-trader",), ("person list",), ("content view youtube:abc123def45",),
            ("content get youtube:abc123def45",), ("vocab list",), ("vocab lookup breakout",), ("gap list",), ("seen stats",), ("skill list",), ("card",), ("card list --format text",), ("query --sql", "SELECT 1 AS n"), ("content add --run 3 --file r.json",), ("person classes",))]
        + [c("card validate --ui --file k.json", k=card(claim="sell it", kind="nosuch")), c("card get 1", env={"FSH_UI": "1", "COLUMNS": "90"}), c("card list --ui"), c("content add --run 3 --ui --file r.json", r={}, env={"COLUMNS": "120"})],
    "help": [
        c(""), c("--help"), c("nosuch"), c("--nosuch"), c("card --help"), c("card get --help"), c("card search -h"), c("person --help"), c("person link --help"), c("person link add --help"), c("person list --help"), c("search --help"), c("stats --help"), c("skill --help"), c("skill get --help"),
        c("card get --nosuch 1"), c("card get 1 2"), c("card get 1 --run x"), c("card list --limit"), c("card list --form text --lim 1"), c("card get --format text"), c("card get --format xml 1"), c("person"), c("person link"), c("stats extra"), c("card list --help", env={"COLUMNS": "60"})],
}


# --- replay ---------------------------------------------------------------------------------------------

STAMPS = ((r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "%Y-%m-%dT%H:%M:%SZ"), (r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "%Y-%m-%d %H:%M:%S"), (r"\d{8}T\d{6}Z", "%Y%m%dT%H%M%SZ"))


def plain(text: str, folder: Path, since: float) -> str:
    """Without what changes by itself: the time of the run (a time from the data stays), how long a command took, the folder it ran in, and
    the version of SQLite of this Python."""
    def stamp(m: re.Match[str], form: str) -> str:
        t = calendar.timegm(time.strptime(m[0], form))
        return "<now>" if since - 2 <= t <= time.time() + 3700 else m[0]

    for pattern, form in STAMPS:
        text = re.sub(pattern, lambda m, f=form: stamp(m, f), text)
    today = "|".join({time.strftime("%Y-%m-%d", time.gmtime(t)) for t in (since, time.time())})
    text = re.sub(rf'("(?:said_on|day_said|since)": ?"|today is )(?:{today})', r"\g<1><today>", text)
    text = re.sub(rf'("month": ?")(?:{"|".join({d[:7] for d in today.split("|")})})"', r'\g<1><month>"', text)
    text = re.sub(r'("days(?:_old)?": ?)[01]\b', r"\g<1>0", text)  # over midnight
    text = re.sub(r'("elapsed_ms": ?)\d+', r"\g<1>0", text)
    text = re.sub(r"(?m)^ +\d+ ms$", "<ms>", text)
    return text.replace(str(folder), "<dir>").replace(f'"sqlite_version":"{sqlite3.sqlite_version}"', '"sqlite_version":"<sqlite>"')


def errors(text: str) -> str:
    """Standard error without the lines of a traceback, which name files and lines of the code: its last line stays."""
    return re.sub(r"(?ms)^Traceback \(most recent call last\):\n.*?^(?=\S)(?!Traceback|During|The above)", "<traceback>\n", text)


def prepare(folder: Path, name: str) -> None:
    from tests.fixtures.legacy.make_v1_db import make_v1_db
    (folder / "home").mkdir()
    db = sqlite3.connect(folder / "home/knowledge.db")
    db.executescript((ROOT / "tests/fixtures/old_home/knowledge.sql").read_text(encoding="utf-8"))
    db.executemany("INSERT INTO history_entries (url, title, visit_count) VALUES (?, ?, ?)", [("https://example.org/a", "A", 3), ("https://example.org/b", "B", 1)])
    db.execute("UPDATE card_citations SET added_at = strftime('%Y-%m-%dT%H:%M:%SZ','now')")  # stored now: with the years a quote counts less, and the recorded answers would change
    if name == "words only":
        db.execute("DELETE FROM embeddings")
    db.commit()
    db.execute("PRAGMA journal_mode = WAL")
    db.close()
    if stores.POSTGRES:
        stores.settle(folder / "home/knowledge.db")
    elif name not in ("database", "old schema", "new", "run", "vocab"):  # who works on what is kept since migration 010, whom a text means since 011, how well a card is supported since 013
        from fsh.core import migrations
        from fsh.core.db import connect
        conn = connect(folder / "home/knowledge.db")
        migrations.migrate(conn)
        conn.close()
        shutil.rmtree(folder / "home/backups", ignore_errors=True)
    make_v1_db(folder / "v1.db")
    chunks = (b"IHDR" + struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0), b"IDAT" + zlib.compress((b"\0" + b"\x0a\x14\x1e" * 16) * 16, 0), b"IEND")  # not packed, so the same bytes everywhere
    (folder / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(k) - 4) + k + struct.pack(">I", zlib.crc32(k)) for k in chunks))


def environment(folder: Path, more: dict[str, str]) -> dict[str, str]:
    """Nothing of this machine but the folder of the system's own programs."""
    mark = [p for p in os.environ.get("PATH", "").split(":") if p.startswith("/nonexistent/")]  # the test run that a helper process belongs to (`conftest.py`)
    base = {"PATH": ":".join(["/usr/bin:/bin", *mark]), "HOME": str(folder), "LANG": "C.UTF-8", "FSH_HOME": str(folder / "home"), "FSH_EMBED_PROVIDER": "hashing", "COLUMNS": "120",
            **{n: "" for n in ("FSH_DB", "FINSOCNET_ROOT", "FINSOCNET_HOME", "KNOWLEDGE_DB_PATH", "FSH_RUN_ID", "FSH_UI", "FSH_UI_COLOR", "FSH_LOG_LEVEL", "FSH_EMBED_MODEL")}, "FSH_NO_DAEMON": "1"}
    env = {**base, **{k: v.replace("{dir}", str(folder)) for k, v in more.items()}}
    return {**env, **stores.on_the_server(env, more)}


def replay(name: str, start: list[str]) -> list[dict[str, Any]]:
    """Every command of a scenario as `<start> <argv>` in processes of their own, with what it answered."""
    folder = Path(tempfile.mkdtemp(prefix="fsh-kb-"))
    try:
        out, since = [], time.time()
        prepare(folder, name)
        for case in SCENARIOS[name]:
            for file, body in case.files.items():
                (folder / file).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
            p = subprocess.run([*start, *[a.replace("{dir}", str(folder)) for a in case.argv]], capture_output=True, cwd=folder, env=environment(folder, case.env), timeout=120,
                               **({"input": case.stdin.encode()} if case.stdin is not None else {"stdin": subprocess.DEVNULL}))
            out.append({"argv": case.argv, "code": p.returncode, "out": plain(p.stdout.decode(), folder, since), "err": errors(plain(p.stderr.decode(), folder, since))})
        return out
    finally:
        shutil.rmtree(folder)


def answers(name: str) -> list[dict[str, Any]]:
    return json.loads((ANSWERS / f"{name.replace(' ', '_')}.json").read_text(encoding="utf-8"))


def tree(p: argparse.ArgumentParser) -> dict[str, Any]:
    """All that a parser says and accepts (what is not set is left out), without the text that each version of Python makes of it."""
    actions = []
    for a in p._actions:
        d = {k: getattr(a, k) for k in ("option_strings", "dest", "nargs", "const", "default", "required", "help", "metavar")}
        d |= {"does": type(a).__name__, "type": getattr(a.type, "__name__", None), "choices": list(a.choices) if a.choices is not None else None}
        if isinstance(a, argparse._SubParsersAction):
            d |= {"helps": {h.dest: h.help for h in a._choices_actions}, "parsers": {n: tree(q) for n, q in a.choices.items()}}
        actions.append({k: v for k, v in d.items() if v not in (None, False, [])})
    return {"prog": p.prog, "description": p.description, "actions": actions}


def main() -> None:
    from fsh.core.kb_cli import build_parser  # the old code has it, the new code does not
    (ANSWERS / "parsers.json").write_text(json.dumps(tree(build_parser()), ensure_ascii=False) + "\n", encoding="utf-8")
    with ThreadPoolExecutor(4) as pool:
        for name, got in zip(SCENARIOS, pool.map(lambda n: replay(n, [sys.argv[1], "kb"]), SCENARIOS)):
            (ANSWERS / f"{name.replace(' ', '_')}.json").write_text(json.dumps(got, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(f"{name}: {len(got)} answers")


if __name__ == "__main__":
    main()
