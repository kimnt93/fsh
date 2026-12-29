"""LCK-R1: about every column with text of every table somebody has decided whether an agent outside a session may read it. A column that a migration adds
turns this red until it stands in `outside.COLUMNS`, or here with the reason why no word of a stranger stands in it."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from fsh.core import forget, outside
from fsh.core.db import columns, tables
from tests import stores

ROOT = Path(__file__).resolve().parents[2]
ID = "an id: one that says something to a machine is shown in another form (`fsh/core/shown.py`)"
FIXED = "a day, a hash that fsh has made of nothing a stranger wrote, a word from a list of fsh, or the name of a program, a skill or a model"
AGENT = "an agent has written it, no source: one in a session only after its check (AGT-R6), and one outside a session has read no text"
CARD = "the card, which is what an agent works with. A session stores it after its check (AGT-R6); one from before sessions existed was read by an agent with a shell when it was made"
CLOSED = "fsh keeps it for itself: no command shows it, and a question in SQL does not get the table (`lite.CLOSED`, `pg`)"
PLACE = "a path below the home folder that fsh has made"
OPEN: dict[str, dict[str, str]] = {
    "agent_runs": {"goal stats_json errors_json": AGENT, "skill harness model started_at finished_at outcome": FIXED},
    "agent_sessions": {"content_id": ID, "kind site program program_version model prompt_version started_at finished_at result stopped": FIXED},
    "browser_sessions": {"domain platform earliest_expiry bundle_id imported_at verified_at login_state": FIXED},
    "browser_texts": {"content_id": ID, "site read_at": FIXED},
    "budget_usage": {"platform window_kind window_start": FIXED},
    "card_citations": {"content_id person_id": ID, "speaker_role stance added_at evidence_level said_on withdrawn_at skill_version": FIXED},
    "card_history": {"at": FIXED},
    "card_links": {"rationale": AGENT, "relation created_at": FIXED},
    "card_suspensions": {"why": AGENT, "suspended_at ended_at": FIXED},
    "common_words": {"word": CLOSED, "counted_at": FIXED},
    "content_segments": {"content_id person_id": ID, "kind": FIXED},
    "contents": {"id source_id person_id parent_content_id duplicate_of": ID, "platform content_type published_at language fetch_method fetched_at process_status processed_with processed_at created_at updated_at": FIXED},
    "contradiction_moves": {"state by at": FIXED},
    "dedup_decisions": {"rationale review_note": AGENT, "fingerprint": "a hash of the card without its quote", "candidate_ids_json decision produced_by reviewed created_at transformer_version": FIXED},
    "embeddings": {"ref": ID, "kind model created_at": FIXED, "vector text_hash": "of a card; those of a text are locked (`outside.ASKED`)"},
    "explore_queue": {"origin_ref": ID, "target_kind platform action origin status not_before created_at updated_at": FIXED},
    "feedback": {"target_id": ID, "target_type status created_at": FIXED},
    "forget_salt": {"salt": CLOSED}, "forget_work": {"mark work_json": CLOSED}, "forgotten": {"mark kind at": CLOSED},
    "history_entries": {"last_visit_at bundle_id triage": FIXED},
    "judged_from": {"skill version at": FIXED},
    "knowledge_cards": {"subject claim conditions_json action horizon instruments_json regime_json terms_json aliases_json entities_json numbers_json invalidation notes": CARD,
                        "kind domain category evidence_level status transformer_version produced_by created_at updated_at": FIXED},
    "knowledge_gaps": {"query query_card_json": AGENT, "verdict status filled_by_cards_json created_at updated_at": FIXED},
    "learn_tries": {"site begun_at": FIXED},
    "leases": {"ref": ID, "kind ends_at result": FIXED},
    "legacy_contents": {"id user_id": ID, "platform content_type published_date created_at": FIXED},
    "legacy_hypotheses": {"content_id user_id": ID, "title instrument hypothesis_statement setup_conditions holding_period statistical_claim invalidation_risk category direction": CARD, "timestamp_formatted created_at": FIXED},
    "legacy_id_map": {"old_id new_id": ID, "kind": FIXED},
    "legacy_skills": {"user_id": ID, "skill_name skill_dir description author": AGENT, "platform created_at skill_type version": FIXED},
    "legacy_users": {"id": ID, "topics": AGENT, "platform created_at updated_at": FIXED},
    "lessons": {"observation evidence proposal ref": AGENT, "skill kind status created_at updated_at": FIXED},
    "mentions": {"content_id person_id": ID, "role status created_at": FIXED},
    "mistakes": {"skill version old_version cause token program model added_at": "which mistake was tried with which versions, and how it is called in a list of causes"},
    "name_words": {"person_id": ID}, "page_accounts": {"content_id": ID},
    "person_aliases": {"person_id": ID, "platform": FIXED},
    "person_appearances": {"person_id content_id source_id": ID, "role match_status created_at": FIXED},
    "person_calls": {"person_id": ID, "call": "a hash of the call of an agent"},
    "person_decisions": {"person_id": ID, "answer by created_at removed_at proposed ground skill_version": FIXED},
    "person_images": {"person_id": ID, "path": PLACE, "kind platform sha256 mime fetched_at": FIXED},
    "person_links": {"person_id source_id": ID, "kind platform match_status created_at updated_at": FIXED},
    "person_merge_rows": {"key": ID, "tab": FIXED},
    "person_merges": {"src dst": ID, "by src_updated_at created_at undone_at undone_by": FIXED},
    "person_names": {"person_id": ID},
    "person_reviews": {"kind status created_at": FIXED},
    "person_skills": {"person_id": ID, "skill_name title summary content_markdown rules_json": "of a rulebook without words of a text", "category source_card_ids_json produced_by updated_at": FIXED},
    "persons": {"id merged_into": ID, "avatar_path": PLACE, "trading_style primary_markets verified_records domains relevance": AGENT, "visibility status created_at updated_at avatar_sha256 avatar_mime avatar_fetched_at profession": FIXED},
    "quote_states": {"person_id": ID, "at said_on stance evidence_level kind": FIXED},
    "sample_answers": {"by answer cause skill_version created_at": CLOSED}, "samples": {"skill version why drawn_at": CLOSED},
    "schema_migrations": {"name applied_at": FIXED},
    "seen_items": {"key source_id": ID, "platform kind status first_seen last_seen": FIXED},
    "segment_translations": {"content_id": ID, "source_lang created_at": FIXED},
    "shown_ids": {"id": CLOSED, "shown": CLOSED},
    "skill_versions": {"skill version state pages_json since why by": "the instructions for a session, which come with fsh, and who has changed their state"},
    "source_pauses": {"source_id": ID, "site paused_at resumed_at resumed_by": FIXED},
    "sources": {"id person_id": ID, "avatar_path": PLACE, "platform kind last_crawled_at status created_at avatar_sha256": FIXED},
    "take_back_rows": {"tab before after": CLOSED}, "take_backs": {"skill site version at undone_at": FIXED},
    "vector_log": {"kind model": FIXED, "ref": ID},
    "vocabulary": {"term label facet aliases_json broader definition status merged_into created_at": "a term that came with fsh, or that an agent has added after its check"},
    "worked_texts": {"content_id source_id": ID, "site at": FIXED},
}


@pytest.fixture(scope="module")
def schema() -> dict[str, set[str]]:
    """Every column that can hold a word, on the database of this run."""
    conn = stores.memory(ready=True)
    found = {t: {c.name for c in columns(conn, t) if not re.fullmatch(r"(?i)integer|bigint|real|double precision", c.type)} for t in tables(conn) if "_fts" not in t and not t.startswith(("sqlite_", "fsh_"))}
    return {t: there for t, there in found.items() if there}


def _open(table: str) -> dict[str, str]:
    said = [(c, why) for cs, why in OPEN.get(table, {}).items() for c in cs.split()]
    assert len(dict(said)) == len(said), f"a column of {table} stands there twice"
    return dict(said)


def test_lck_r1_every_column_with_text_is_decided_about(schema):
    assert set(OPEN) | set(outside.COLUMNS) == set(schema)
    for table, there in schema.items():
        locked = outside.COLUMNS.get(table)
        always = set(locked.columns) if locked and table != "person_skills" else set()
        assert always | set(_open(table)) == there, table
        assert not always & set(_open(table)), f"{table}: a locked column has a reason to be open"


def test_lck_r1_what_others_have_said_is_locked_or_an_id(schema):
    """`fsh forget` knows for each column whether it holds words that others have said: the two lists say the same about them."""
    for table, there in schema.items():
        for column in sorted(there):
            how = forget.COLUMNS[table].get(column) or forget.COLUMNS[table]["*"]
            if how == "kept" and column not in getattr(outside.COLUMNS.get(table), "columns", {}):
                assert _open(table)[column] in (ID, PLACE), (table, column)
    assert outside.COLUMNS["person_decisions"].columns["quote"] == outside.EMPTY


def test_lck_r1_every_locked_column_holds_a_known_form(schema):
    words = {outside.NAMED, outside.QUEUED, outside.BESIDE, outside.NUMBERS, outside.EMPTY, outside.NOTHING, outside.LIST, outside.OBJECT}
    for table, locked in outside.COLUMNS.items():
        for column, how in locked.columns.items():
            assert column in schema[table] and (how.split(" ")[0] in words or table == "dedup_decisions"), (table, column, how)


def test_lck_r1_the_server_guards_the_same_columns():
    """The migration for PostgreSQL makes its triggers and its list of names from the same table: whoever changes `outside.COLUMNS`, `WRITES` or `KEEPS` writes another migration."""
    sql = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "migrations" / "postgres").glob("*.sql")))
    for table in outside.COLUMNS:
        if columns_ := outside.judged(table):
            assert all(re.search(rf"fsh_names_{table}\b", sql) and re.search(rf"\bNEW\.{c}\b", sql) for c in columns_), table
    for table in outside.KEEPS:
        assert all(re.search(rf"CREATE TRIGGER fsh_keep_{c} BEFORE UPDATE OF {c} ON {table}\b", sql) for c in outside.judged(table)), table
