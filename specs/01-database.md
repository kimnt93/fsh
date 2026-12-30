# 01 — Database

One database holds everything: a SQLite file, or the schema `fsh` of a PostgreSQL server ([ADR-017](README.md#adr-017--one-interface-two-databases-owner-issue-46)). Which one, and where: `docs/configuration.md`. This document is the normative schema; it is written in the words of SQLite. Migration `003_v2_schema` creates it from the v1 database.

---

## 1. Two databases, one interface

| Module | Knows |
|---|---|
| `fsh/core/config.py`, `server.py` | the settings that dth, hph and fsh share (DB-1 to DB-4), and how a text loses its password (DB-7). Nothing is opened there |
| `fsh/core/db.py` | the one interface. Every other module asks here, and does not know which database answers. One function, `_of`, holds the choice |
| `fsh/core/lite.py` | only SQLite: the file and its mode, the pragmas, FTS5, copies |
| `fsh/core/pg.py`, `wording.py`, `words.py` | only PostgreSQL: the connection (SQLAlchemy 2 with psycopg 3), the words of a statement, the words of a text |

**A statement is written once**, in the words of SQLite, and goes to `conn.execute`. On a server `wording.py` changes its words when it is run, and what PostgreSQL lacks (`json_each`, `instr`, `strftime`, `group_concat`, `GLOB`, …) is a function of the schema. No rule of fsh stands twice; only the word index, the vectors' store, the pragmas, copies and the lock are written for each. The connection of `pg.py` speaks as a `sqlite3.Connection` in autocommit mode: rows by number and name, `lastrowid`, `rowcount`, the same classes of errors.

**On SQLite** every connection sets:

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 10000;
PRAGMA synchronous = NORMAL;
```

SQLite ≥ 3.38 is required (JSON functions built in, FTS5 enabled). A file with the tables of another tool is refused before anything is written, a pragma too (DB-5). No command on SQLite loads SQLAlchemy or psycopg.

**On a server**: PostgreSQL ≥ 16, encoding UTF8, no extension. Every text column is `COLLATE "C"`, so the order does not depend on how the server was set up. All of fsh is in the schema `fsh`, and it touches no other.

**Writing.** `transaction(conn)` is `BEGIN IMMEDIATE`: one writer at a time, and what it reads before it writes stays true. On a server it takes one advisory lock for the whole schema first, and so does a single writing statement. Another writer waits 10 seconds, then `database is locked`. Readers wait for nobody. A connection that was opened to read writes nothing, whatever begins. Where an error of a rule is caught and the work goes on, it is inside `savepoint(conn, name)`: on a server an error would end the whole transaction.

JSON columns are TEXT holding valid JSON (`json_valid()` CHECK constraints below). Read with `json.loads`, write with `json.dumps(ensure_ascii=False, separators=(",", ":"))`.

### 1.1 The word index and the vectors on a server

FTS5 is a part of SQLite. On a server the tables with the same names hold for each row the list of its words, split in Python as FTS5 does (`words.py`: `unicode61`, without marks, `porter`), and `bm25` is the same formula. The words of a text are made at the end of the transaction that writes it, so nobody finds a text halfway. A question in the language of FTS5 is read by FTS5 itself. Vectors are the same bytes in both, and Python reads all of them: no extension.

### 1.2 What a server is told beside the tables

- **Names.** An agent may see a name only when `outside.why_not` allows it, and that is Python. The answer is stored with each name (`fsh_names`), together with a number that stands for the rules which gave it. A name without an answer, or with one of other rules, is withheld: also one that another program has written, and one from before the login was made.
- **The login for a question of an agent** (`AGT-R3`, `FPG-R3`), `fsh_reader_<database>`. After every `init` and `migrate`, `settle` makes the views `fsh.fsh_ask_<table>` anew: one for each table of `outside.COLUMNS` and `outside.ASKED` and for each view that reads one. They belong to the user of the database, are `security_barrier`, and leave out the words from outside. The login may `SELECT` these views and the tables without such words, and has no right to anything else: not to the tables themselves, the word indexes, the common words or their statistics; it cannot create a table, a temporary object or a role, and inherits nothing. A question names `contents` and means `fsh.fsh_ask_contents`. A migration may change every table, because the views go with it and come back with `settle`; views of another version are not used until then.
- **Its password** is calculated (HMAC-SHA-256 of the user's own password with the name of the database) and goes to the server only in its SCRAM form. A login of that name which fsh did not make, or which can do more, is left alone and the question refused. `docs/configuration.md` says when none is made and how to remove it.
- **Statistics.** PostgreSQL keeps samples of columns in `pg_stats`. No column with free text has one (`STATISTICS 0`); only a column whose CHECK is a list of allowed words keeps them.

### 1.3 Where the two differ

`tests/unit/test_same_answers.py`, `tests/integration/test_two_databases.py` and the recorded answers hold everything else equal: rows, their order, links and codes of errors.

| What | SQLite | A server |
|---|---|---|
| a text with a zero byte (`\0`) | stored | `VALIDATION_ERROR`: PostgreSQL stores none. Written as `\u0000` inside JSON it is stored, and read as `\ufffd` by a statement |
| the score of a word search | | may differ behind the ninth digit, so two equal ones may change places. A query with a `NOT` inside an `OR`, or with several words behind the `NOT`, finds the same rows and may order them differently; fsh writes no `NOT` itself. SQLite gives one row two scores when an `AND` inside an `OR` holds an `OR` with a phrase, a `NEAR` or a column: an earlier row with the words, but not in the right place, makes it lose a word that it has read ahead. The server counts that word. fsh orders by no such query of its own; an entry of `fts_queries` can be one |
| `INSERT OR IGNORE` with a value that a CHECK or NOT NULL refuses | ignored without a word | an error. No statement of fsh relies on it |
| the hour `24:00`, the year `0000`, a number alone (the Julian day) as a time | read | no time, `NULL`. fsh looks at the form of a day before it reads one |
| `fsh query`: a number, true or false out of JSON | a number | a text, unless `CAST` makes a number of it |
| `fsh query`: a text compared with a number, a text as a truth | works | refused |
| `fsh query` without `ORDER BY` | mostly by the number of the row | in any order. For an agent the tables with words from outside come by their key, so the order says nothing of a hidden word |
| `fsh query`: names | `main.` and `temp.` before a table, `sqlite_master`, `[name]` | `fsh.` before a table, `pg_tables`, `"name"` |
| `fsh query`: functions | all of SQLite | those of PostgreSQL, and `json_extract`, `json_each`, `json_array_length`, `json_set`, `json_remove`, `instr`, `substr`, `iif`, `ifnull`, `group_concat`, `strftime`, `date`, `datetime`, `julianday`, `unixepoch`, `hex`, `round`, `max` and `min` of two values |
| the tables of a word index | with those of FTS5 | with `words` and `size`; there are none beside them |
| `kb migrate`, `kb backup`, `kb doctor`, `kb init`, `forget`, `home move` | | `docs/operations.md`, "A store on a server" |
| a key of more than 2,700 bytes | | the index holds its beginning and its SHA-256; the answer is the same |

### 1.4 How the next migration is added

1. Take the next free number. Both folders have the same numbers from `019` on, and a test fails when one lacks a number.
2. `migrations/NNN_name.sql` (or `.py` with `def up(conn)`) for SQLite, as always; section 5.1 says how it is run.
3. `migrations/postgres/NNN_name.sql` (or `.py`) in the words of PostgreSQL. A server begins with `019_start.sql`, which holds the whole schema of that day; never edit it after release. In a new table: `text COLLATE "C"`, `bigint`, `double precision`, `bytea`; keys, CHECKs and defaults as on SQLite; `ALTER COLUMN … SET STATISTICS 0` for a column with free text; a `COMMENT ON COLUMN` with the type that SQLite calls it, because `kb schema` shows that; a number that fsh does not give itself comes from the trigger `fsh_number`.
4. A column with words from outside goes into `outside.COLUMNS` and `forget.COLUMNS` as before. The views of the login follow by themselves.
5. `tests/unit/test_same_answers.py` compares tables, columns, keys, links, allowed values and first rows of both. All steps of one number are one transaction on both; on SQLite a copy is made before, on a server none is, and `kb migrate` says so.

---

## 2. Schema (normative DDL)

The DDL below is stored as `migrations/003_v2_schema.sql` and executed by `migrations/003_v2_schema.py` (§5).

### 2.1 Runs (written first; everything references them)

```sql
CREATE TABLE agent_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    skill         TEXT NOT NULL,
    goal          TEXT,
    harness       TEXT,                    -- 'claude-code','codex','hermes','pi','omp','openclaw','manual'
    model         TEXT,                    -- 'claude-opus-5-5'
    parent_run_id INTEGER REFERENCES agent_runs(id),
    started_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    finished_at   TEXT,
    outcome       TEXT CHECK (outcome IN ('success','partial','failed','aborted')),
    stats_json    TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(stats_json)),
    errors_json   TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(errors_json))
);
```

`produced_by` everywhere below is derived as `<harness>/<model>` from the run.

### 2.2 Sources, contents, segments

```sql
CREATE TABLE sources (
    id               TEXT PRIMARY KEY,                 -- '<platform>:<kind>:<native>'
    platform         TEXT NOT NULL,
    kind             TEXT NOT NULL,                    -- channel, handle, user, subreddit, group, page, publication, feed,
                                                       -- server, channel_chat, site, forum, repo, query, playlist
    url              TEXT,
    title            TEXT,
    person_id        TEXT REFERENCES persons(id),      -- owner when the source belongs to one person
    requires_session INTEGER NOT NULL DEFAULT 0,
    crawl_cursor     TEXT,
    last_crawled_at  TEXT,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','blocked','gone','needs_review')),
    notes            TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_sources_platform ON sources(platform);
CREATE INDEX idx_sources_person   ON sources(person_id);

CREATE TABLE contents (
    id                 TEXT PRIMARY KEY,               -- '<platform>:<native_id>'
    source_id          TEXT REFERENCES sources(id),
    platform           TEXT NOT NULL,
    content_type       TEXT NOT NULL,                  -- video, short, stream, episode, post, thread, chat_window, article,
                                                       -- paper, book, filing, page, question, repo, file, idea, script
    url                TEXT,
    title              TEXT,
    description        TEXT,
    author_handle      TEXT,
    author_platform_user_id TEXT,
    person_id          TEXT REFERENCES persons(id),    -- main author/owner once matched
    published_at       TEXT,
    language           TEXT,
    duration_sec       INTEGER,
    metrics_json       TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metrics_json)),
    links_json         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(links_json)),
    mentions_json      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(mentions_json)),
    media_json         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(media_json)),
    extra_json         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extra_json)),
    parent_content_id  TEXT REFERENCES contents(id),
    raw_path           TEXT,
    fetch_method       TEXT,
    fetched_at         TEXT,
    content_hash       TEXT,
    duplicate_of       TEXT REFERENCES contents(id),
    process_status     TEXT NOT NULL DEFAULT 'new' CHECK (process_status IN
                       ('metadata_only','new','processing','processed','failed','skipped_duplicate','needs_review')),
    processed_upto_seq INTEGER NOT NULL DEFAULT -1,    -- last segment seq the miner finished
    cards_count        INTEGER NOT NULL DEFAULT 0,
    processed_with     TEXT,                           -- transformer version, e.g. 'kt-1.0'
    processed_at       TEXT,
    process_error      TEXT,
    summary            TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_contents_source ON contents(source_id);
CREATE INDEX idx_contents_status ON contents(process_status);
CREATE INDEX idx_contents_hash   ON contents(content_hash);
CREATE INDEX idx_contents_person ON contents(person_id);

CREATE TABLE content_segments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id     TEXT NOT NULL REFERENCES contents(id),
    seq            INTEGER NOT NULL,
    kind           TEXT NOT NULL,                      -- transcript, post, comment, reply, message, paragraph, page, code,
                                                       -- caption, question, answer
    locator_json   TEXT NOT NULL CHECK (json_valid(locator_json)),
    author_handle  TEXT,
    person_id      TEXT REFERENCES persons(id),        -- set by attribution
    speaker_hint   TEXT,
    text           TEXT NOT NULL,
    UNIQUE (content_id, seq)
);
CREATE INDEX idx_segments_person ON content_segments(person_id);

CREATE VIRTUAL TABLE segments_fts USING fts5(
    text,
    content = 'content_segments', content_rowid = 'id',
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TRIGGER segments_ai AFTER INSERT ON content_segments BEGIN
  INSERT INTO segments_fts(rowid, text) VALUES (NEW.id, NEW.text);
END;
CREATE TRIGGER segments_ad AFTER DELETE ON content_segments BEGIN
  INSERT INTO segments_fts(segments_fts, rowid, text) VALUES ('delete', OLD.id, OLD.text);
END;
CREATE TRIGGER segments_au AFTER UPDATE OF text ON content_segments BEGIN
  INSERT INTO segments_fts(segments_fts, rowid, text) VALUES ('delete', OLD.id, OLD.text);
  INSERT INTO segments_fts(rowid, text) VALUES (NEW.id, NEW.text);
END;
```

### 2.3 Persons

```sql
CREATE TABLE persons (
    id               TEXT PRIMARY KEY,
    canonical_name   TEXT NOT NULL,
    moniker          TEXT,
    bio              TEXT,
    avatar_url       TEXT,
    trading_style    TEXT,
    primary_markets  TEXT,
    verified_records TEXT,
    visibility       TEXT NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private_source')),
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged')),
    merged_into      TEXT REFERENCES persons(id),
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE person_aliases (
    alias_key  TEXT NOT NULL,       -- normalized: casefold, strip leading '@' / 'u/', remove diacritics, collapse spaces
    alias      TEXT NOT NULL,       -- display form
    platform   TEXT NOT NULL DEFAULT '',   -- '' = any platform
    person_id  TEXT NOT NULL REFERENCES persons(id),
    PRIMARY KEY (alias_key, platform)
);
CREATE INDEX idx_alias_person ON person_aliases(person_id);

CREATE TABLE person_appearances (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id        TEXT NOT NULL REFERENCES persons(id),
    content_id       TEXT REFERENCES contents(id),
    source_id        TEXT REFERENCES sources(id),
    role             TEXT NOT NULL CHECK (role IN ('owner','guest','host','co_host','author','co_author',
                                                    'commenter','member','archive','mentioned')),
    match_confidence REAL NOT NULL DEFAULT 1.0,
    match_status     TEXT NOT NULL DEFAULT 'confirmed' CHECK (match_status IN ('confirmed','needs_review','rejected')),
    evidence         TEXT,
    run_id           INTEGER REFERENCES agent_runs(id),
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (person_id, content_id, source_id, role)
);

-- Standalone FTS (aggregates aliases), maintained by triggers.
CREATE VIRTUAL TABLE persons_fts USING fts5(person_id UNINDEXED, names, bio,
    tokenize = "unicode61 remove_diacritics 2");
-- Triggers: persons AFTER INSERT/UPDATE/DELETE and person_aliases AFTER INSERT/DELETE
-- delete the row WHERE person_id = X and re-insert:
--   names = canonical_name || ' ' || COALESCE(moniker,'') || ' ' || (SELECT group_concat(alias,' ') FROM person_aliases WHERE person_id = X)
--   bio   = COALESCE(bio,'')
```

### 2.4 Vocabulary

```sql
CREATE TABLE vocabulary (
    term          TEXT PRIMARY KEY CHECK (term GLOB '[a-z0-9]*' AND term NOT GLOB '*[^a-z0-9_]*'),
    label         TEXT NOT NULL,
    facet         TEXT NOT NULL CHECK (facet IN ('indicator','pattern','setup','order_type','timeframe','metric',
                                                  'concept','instrument','market','event','risk','psychology',
                                                  'process','asset_class','data','tool')),
    aliases_json  TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases_json)),
    broader       TEXT REFERENCES vocabulary(term),
    definition    TEXT,
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged')),
    merged_into   TEXT REFERENCES vocabulary(term),
    run_id        INTEGER REFERENCES agent_runs(id),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE VIRTUAL TABLE vocabulary_fts USING fts5(term, label, aliases, definition,
    tokenize = "unicode61 remove_diacritics 2 tokenchars '_'");
-- Triggers on vocabulary AFTER INSERT/UPDATE/DELETE keep vocabulary_fts in sync (rowid = vocabulary.rowid;
-- aliases = group_concat over json_each(aliases_json) separated by ' ; ').
```

### 2.5 Knowledge cards

```sql
CREATE TABLE knowledge_cards (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    card_version         INTEGER NOT NULL,
    kind                 TEXT NOT NULL CHECK (kind IN ('rule','setup','observation','mechanism','definition','metric','practice')),
    domain               TEXT NOT NULL CHECK (domain IN ('trading_strategy','stock_market','market_microstructure',
                             'macro_economics','valuation','risk_management','psychology','quant_research',
                             'derivatives','crypto','forex','fixed_income','general_finance')),
    category             TEXT NOT NULL CHECK (category IN ('setup_and_screening','entry_and_execution','trade_management',
                             'risk_and_sizing','psychology_and_review','market_dynamics','concept','research_method')),
    subject              TEXT NOT NULL,
    claim                TEXT NOT NULL,
    conditions_json      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(conditions_json)),
    action               TEXT CHECK (action IN ('LONG','SHORT','ADD','EXIT','EXIT_PARTIAL','AVOID','HOLD','SIZE','NONE')),
    horizon              TEXT CHECK (horizon IN ('intraday','overnight','swing_days','swing_weeks','position','n/a')),
    instruments_json     TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(instruments_json)),
    regime_json          TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(regime_json)),
    terms_json           TEXT NOT NULL CHECK (json_valid(terms_json) AND json_array_length(terms_json) >= 1),
    aliases_json         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases_json)),
    entities_json        TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(entities_json)),   -- '$NVDA', 'SPY', 'FOMC'
    numbers_json         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(numbers_json)),
    evidence_level       TEXT NOT NULL CHECK (evidence_level IN ('anecdotal','claimed','backtested','audited')),
    invalidation         TEXT,
    notes                TEXT,
    status               TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged','retired')),
    merged_into          INTEGER REFERENCES knowledge_cards(id),
    transformer_version  TEXT NOT NULL,                 -- 'kt-1.0'
    produced_by          TEXT NOT NULL,
    run_id               INTEGER REFERENCES agent_runs(id),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_cards_status   ON knowledge_cards(status);
CREATE INDEX idx_cards_category ON knowledge_cards(category);
CREATE INDEX idx_cards_merged_into ON knowledge_cards(merged_into) WHERE merged_into IS NOT NULL;
CREATE INDEX idx_cards_gone     ON knowledge_cards(id) WHERE status <> 'active';

CREATE TABLE card_citations (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id                INTEGER NOT NULL REFERENCES knowledge_cards(id),
    content_id             TEXT NOT NULL REFERENCES contents(id),
    segment_seq            INTEGER,                    -- NULL only for legacy citations (quote_verified = 0)
    locator_json           TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(locator_json)),   -- copied from the segment
    person_id              TEXT REFERENCES persons(id),
    author_handle          TEXT,                       -- when no person yet (e.g. anonymous commenter)
    speaker_role           TEXT CHECK (speaker_role IN ('owner','guest','host','co_host','author','co_author',
                                                        'commenter','member','unknown')),
    attribution_confidence REAL NOT NULL DEFAULT 1.0,
    quote                  TEXT NOT NULL,
    quote_verified         INTEGER NOT NULL DEFAULT 1,
    stance                 TEXT NOT NULL DEFAULT 'supports' CHECK (stance IN ('supports','refines','disputes')),  -- disputes: they reject the claim
    run_id                 INTEGER REFERENCES agent_runs(id),
    added_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    evidence_level         TEXT NOT NULL DEFAULT 'claimed' CHECK (evidence_level IN ('anecdotal','claimed','backtested','audited')),  -- of this quote (migration 013)
    said_on                TEXT NOT NULL DEFAULT (date('now')),  -- the last day (UTC) on which it can have been said, never after the day it was stored
    withdrawn_at           TEXT,                       -- taken back (`kb card quote --withdraw`)
    UNIQUE (card_id, content_id, segment_seq)
);
-- `fsh graph` reads some thousand quotes from the first and the last of these alone, without the rows with their texts
CREATE INDEX idx_citations_card    ON card_citations(card_id, withdrawn_at, stance, said_on, content_id, person_id);
CREATE INDEX idx_citations_person  ON card_citations(person_id);
CREATE INDEX idx_citations_content ON card_citations(content_id);
CREATE INDEX idx_citations_person_card ON card_citations(person_id, card_id, withdrawn_at, stance, said_on, content_id);

CREATE TABLE quote_states (            -- what the store knew about a quote from `at` on; written by triggers only; no row is changed later (CNF-R5), except whom it names: by the undo of a merge and by `forget`
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    citation_id    INTEGER NOT NULL REFERENCES card_citations(id),
    at             TEXT NOT NULL,
    said_on        TEXT NOT NULL,
    person_id      TEXT,               -- read through persons.merged_into; NULL: nobody, or it is not settled that they speak there
    stance         TEXT NOT NULL,
    evidence_level TEXT NOT NULL,
    kind           TEXT NOT NULL,      -- of the card
    live           INTEGER NOT NULL CHECK (live IN (0, 1))
);
CREATE INDEX idx_quote_states_citation ON quote_states(citation_id, id, person_id);
CREATE INDEX idx_quote_states_doubt    ON quote_states(citation_id) WHERE person_id IS NULL;
-- VIEW quote_now: each quote as it is now, with the person it counts for (§3.7); the triggers read it

CREATE TABLE contradictions (          -- two cards that say the opposite; follows both through merges
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    card_a INTEGER NOT NULL REFERENCES knowledge_cards(id),
    card_b INTEGER NOT NULL REFERENCES knowledge_cards(id),
    CHECK (card_a < card_b), UNIQUE (card_a, card_b)
);
CREATE INDEX idx_contradictions_b ON contradictions(card_b, card_a);
CREATE TABLE contradiction_moves (     -- the last row is the state now (CNF-R6)
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    contradiction_id INTEGER NOT NULL REFERENCES contradictions(id),
    state            TEXT NOT NULL CHECK (state IN ('open','explained','withdrawn')),
    by               TEXT NOT NULL CHECK (by IN ('agent','owner')),
    reason           TEXT NOT NULL,
    when_a           TEXT, when_b TEXT,                  -- explained: the condition of each card
    added            INTEGER NOT NULL DEFAULT 0,         -- 1: put on card a by this move, 2: on card b
    gap_id           INTEGER REFERENCES knowledge_gaps(id),  -- open for 14 days: the question it became
    run_id           INTEGER REFERENCES agent_runs(id),
    at               TEXT NOT NULL
);

CREATE TABLE card_links (
    from_card  INTEGER NOT NULL REFERENCES knowledge_cards(id),
    to_card    INTEGER NOT NULL REFERENCES knowledge_cards(id),
    relation   TEXT NOT NULL CHECK (relation IN ('related','contradicts','prerequisite','example_of','refines')),
    rationale  TEXT,
    run_id     INTEGER REFERENCES agent_runs(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (from_card, to_card, relation),
    CHECK (from_card <> to_card)
);
CREATE INDEX idx_links_from ON card_links(from_card, to_card, relation, created_at);
CREATE INDEX idx_links_to   ON card_links(to_card, from_card, relation, created_at);

CREATE TABLE card_history (            -- snapshot BEFORE every update/merge/retire; enables undo
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id       INTEGER NOT NULL REFERENCES knowledge_cards(id),
    snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json)),
    reason        TEXT NOT NULL,
    run_id        INTEGER REFERENCES agent_runs(id),
    at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE dedup_decisions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint        TEXT NOT NULL UNIQUE,       -- sha1(quote_key(claim) | content_id | segment_seq): makes commits idempotent
    new_card_json      TEXT NOT NULL CHECK (json_valid(new_card_json)),
    candidate_ids_json TEXT NOT NULL CHECK (json_valid(candidate_ids_json)),
    decision           TEXT NOT NULL CHECK (decision IN ('same','refines','related','contradicts','new','disputes')),
    target_card        INTEGER REFERENCES knowledge_cards(id),   -- existing card for same/refines/disputes
    result_card        INTEGER NOT NULL REFERENCES knowledge_cards(id),  -- card that now holds the citation
    rationale          TEXT NOT NULL,
    produced_by        TEXT NOT NULL,
    run_id             INTEGER REFERENCES agent_runs(id),
    reviewed           TEXT CHECK (reviewed IN ('agreed','overturned')),
    review_note        TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- Standalone FTS: columns are derived from JSON and from citations, so it is NOT an external-content table.
CREATE VIRTUAL TABLE knowledge_cards_fts USING fts5(
    subject, claim, conditions, terms, aliases, entities, quotes,
    tokenize = "porter unicode61 remove_diacritics 2 tokenchars '_'"
);
```

**FTS triggers for cards (must be implemented exactly; tests in `tests/integration/test_card_fts.py`).**

```sql
-- Helper expression used by every trigger, written out in full each time (SQLite has no procedures):
-- INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
-- SELECT k.id, k.subject, k.claim,
--   COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), ''),
--   COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.terms_json)), ''),
--   COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), ''),
--   COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.entities_json)), ''),
--   COALESCE((SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id), '')
-- FROM knowledge_cards k WHERE k.id = <ID>;

CREATE TRIGGER cards_fts_ai AFTER INSERT ON knowledge_cards BEGIN
  <helper with ID = NEW.id>;
END;
CREATE TRIGGER cards_fts_au AFTER UPDATE ON knowledge_cards BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid = OLD.id;
  <helper with ID = NEW.id>;
END;
CREATE TRIGGER cards_fts_ad AFTER DELETE ON knowledge_cards BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid = OLD.id;
END;
CREATE TRIGGER citations_fts_ai AFTER INSERT ON card_citations BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid = NEW.card_id;
  <helper with ID = NEW.card_id>;
END;
CREATE TRIGGER citations_fts_au AFTER UPDATE OF card_id, quote ON card_citations BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid IN (OLD.card_id, NEW.card_id);
  <helper with ID = OLD.card_id>;
  <helper with ID = NEW.card_id>;
END;
```

Why `tokenchars '_'`: vocabulary keys such as `ema_10` must stay one token. Without it, FTS splits `ema_10` into `ema` and `10` and term matching becomes noisy.
Why `remove_diacritics 2`: Vietnamese and other accented text must match with or without accents.

### 2.6 Person skills

```sql
CREATE TABLE person_skills (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id            TEXT NOT NULL REFERENCES persons(id),
    skill_name           TEXT NOT NULL,             -- '<person-id>-core' or a named methodology, e.g. 'minervini-vcp'
    category             TEXT NOT NULL CHECK (category IN ('overview','setup_and_screening','entry_and_execution',
                             'trade_management','risk_and_sizing','psychology_and_review','checklists')),
    title                TEXT NOT NULL,
    summary              TEXT,
    content_markdown     TEXT NOT NULL,
    rules_json           TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(rules_json)),
    source_card_ids_json TEXT NOT NULL CHECK (json_valid(source_card_ids_json)),
    produced_by          TEXT NOT NULL,
    run_id               INTEGER REFERENCES agent_runs(id),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (person_id, skill_name, category)
);
CREATE VIRTUAL TABLE person_skills_fts USING fts5(skill_name, category, title, summary, content_markdown,
    content = 'person_skills', content_rowid = 'id',
    tokenize = "porter unicode61 remove_diacritics 2 tokenchars '_'");
-- Standard external-content triggers (ai / ad / au) as for segments_fts.
```

### 2.7 Exploration, sessions, budgets, learning

```sql
CREATE TABLE explore_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    target          TEXT NOT NULL,              -- URL, handle, content id, query text, person id
    target_kind     TEXT NOT NULL CHECK (target_kind IN ('url','handle','source','content','query','person','book','paper')),
    platform        TEXT NOT NULL DEFAULT '',   -- '' = unknown; the agent decides
    action          TEXT NOT NULL DEFAULT 'fetch' CHECK (action IN ('fetch','list','profile','search','crawl_source')),
    origin          TEXT NOT NULL CHECK (origin IN ('user','mention','gap','history','citation','person_crosslink',
                                                    'search_result','source_refresh','retry')),
    origin_ref      TEXT,
    reason          TEXT,
    priority        REAL NOT NULL DEFAULT 0.5 CHECK (priority BETWEEN 0 AND 1),
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','done','failed','deferred','skipped')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    not_before      TEXT,                       -- set on RATE_LIMITED / LOGIN_REQUIRED
    last_error      TEXT,
    run_id          INTEGER REFERENCES agent_runs(id),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (target, platform, action)
);

CREATE TABLE knowledge_gaps (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    query                TEXT NOT NULL,
    query_card_json      TEXT CHECK (query_card_json IS NULL OR json_valid(query_card_json)),
    verdict              TEXT NOT NULL CHECK (verdict IN ('no_answer','weak_answer','conflicting')),
    status               TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','exploring','filled','wont_fill')),
    filled_by_cards_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(filled_by_cards_json)),
    asked_count          INTEGER NOT NULL DEFAULT 1,
    run_id               INTEGER REFERENCES agent_runs(id),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE history_entries (
    url           TEXT PRIMARY KEY,
    title         TEXT,
    visit_count   INTEGER,
    last_visit_at TEXT,
    bundle_id     TEXT,
    triage        TEXT NOT NULL DEFAULT 'pending' CHECK (triage IN ('pending','queued','not_relevant'))
);

CREATE TABLE browser_sessions (         -- METADATA ONLY. Never cookie values.
    domain          TEXT PRIMARY KEY,   -- registrable domain, e.g. 'x.com'
    platform        TEXT,               -- written by the earlier session bridge; NULL for unknown domains
    cookie_count    INTEGER NOT NULL,
    earliest_expiry TEXT,               -- NULL = session cookies only
    has_local_storage INTEGER NOT NULL DEFAULT 0,
    bundle_id       TEXT NOT NULL,
    imported_at     TEXT NOT NULL,
    verified_at     TEXT,
    login_state     TEXT NOT NULL DEFAULT 'unknown' CHECK (login_state IN ('logged_in','logged_out','checkpoint','unknown'))
);

CREATE TABLE budget_usage (
    platform     TEXT NOT NULL,
    window_kind  TEXT NOT NULL CHECK (window_kind IN ('minute','hour','day')),
    window_start TEXT NOT NULL,         -- UTC, truncated to the window
    count        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (platform, window_kind, window_start)
);

CREATE TABLE lessons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER REFERENCES agent_runs(id),
    skill       TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('data_fix','vocabulary','few_shot','instruction','script_bug','platform_change','other')),
    observation TEXT NOT NULL,
    evidence    TEXT,               -- ids, error text, example
    proposal    TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','applied','proposed','rejected','duplicate')),
    ref         TEXT,               -- branch / commit / PR / card ids
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL CHECK (target_type IN ('card','answer','person_match','dedup','person_skill','gap')),
    target_id   TEXT NOT NULL,
    rating      INTEGER NOT NULL CHECK (rating IN (-1,0,1)),
    comment     TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','handled')),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
```

### 2.8 Views

```sql
-- The quotes that say what the card says: neither taken back nor against it.
CREATE VIEW card_backing AS SELECT * FROM card_citations WHERE withdrawn_at IS NULL AND stance <> 'disputes';

-- card_stats(card_id, citations, persons, contents, contradictions): counts over card_backing, and the open contradictions of the card
-- and of the cards merged into it (migrations/013_support.sql). The support of a card is in no view: fsh/core/support.py.

CREATE VIEW person_stats AS
SELECT p.id AS person_id,
       (SELECT COUNT(DISTINCT card_id) FROM card_backing WHERE person_id = p.id) AS cards,
       (SELECT COUNT(*) FROM person_appearances WHERE person_id = p.id AND match_status = 'confirmed') AS appearances,
       (SELECT COUNT(*) FROM sources WHERE person_id = p.id) AS sources
FROM persons p WHERE p.status = 'active';
```

---

## 3. Write Semantics (implemented in `fsh.core`, exposed by `kb`)

### 3.1 `add_content(record, run_id)`

1. Validate against `content_record.schema.json`. Upsert `sources` row from `record.source` (insert if missing; update `title`/`url` if changed).
2. If `contents.id` does not exist: insert content + all segments. Compute `content_hash = hash_text(concat(segment texts))`.
   - If another content with the same hash exists and total text ≥ 500 chars: set `duplicate_of`, `process_status = 'skipped_duplicate'`. Return `status: "duplicate"`.
   - Else `process_status = 'new'` (or `'metadata_only'` when there are zero segments). Return `status: "created"`.
3. If it exists (re-fetch):
   - Update metadata columns and `metrics_json`, `fetched_at`.
   - A text that a source has named and the file that holds it whole (`fetch_method` `document:…`) are one row, in whatever order they come (`PAP-R1`). For each column the better word stays: what the source says, then what the caller of `fsh read document` says, then what the file says of itself, then the last part of its address; of two that are worth the same the newer one. `extra.said_by` names the columns that no source has given. Platform, type, source, address, `raw_path` and `fetch_method` are those of the source; what is known of the file, with its own address, stands under `extra.whole_text`; the links of both stay.
   - Segments are **append-only**. Match incoming segments to stored ones by `locator_json` identity key (`comment_id`, `message_id`, `start_sec`, `page`, `para`; a `para` within its `chapter`, and with `"of": "whole text"` apart from the abstract, `PAP-R4`). Matched: if text differs and no citation references that `seq`, update text; if cited, keep stored text and add warning. Unmatched: append with next `seq`.
   - If segments were appended and status was `processed`, set status back to `new` (miner resumes from `processed_upto_seq + 1`). Return `status: "updated"`, `segments_added: N`.
4. `metadata_only` contents (catalog entries without text) become `new` when a later fetch adds segments.

### 3.2 `commit_decision(decision, run_id)` — atomic per decision

Runs inside one `BEGIN IMMEDIATE` transaction (batch files: one SAVEPOINT per decision; a failed decision rolls back only itself).

1. Validate `decision.schema.json`; validate `new_card` with `validate_card` (schema, grammar, vocabulary, quote check against `content_segments(content_id, segment_seq)` and the next 2 segments).
2. Compute `fingerprint`. If it exists in `dedup_decisions` → return `status: "already_committed"` with the stored result (idempotent retry).
3. By `decision`:
   - `same`: target must be `active` (else `CONFLICT`). Insert citation (stance `supports`). Union `aliases` and `entities` from new card into target (snapshot to `card_history` first if changed). Raise the card to the evidence of its strongest live quote (`CNF-R7`; with a snapshot, too).
   - `refines`: target must be `active`. Snapshot target to `card_history`. Apply `updates` (only fields allowed in 03 §3.4). Insert citation (stance `refines`). Raise the card as for `same`.
   - `related` / `contradicts`: insert new card + citation; insert every entry of `links` (at least one link required whose relation equals the decision).
   - `new`: insert new card + citation; insert `links` if any.
   - `disputes`: target must be `active`. Insert citation (stance `disputes`); no card is made, and the target keeps its evidence level.
   - Every citation brings the `evidence_level` of `new_card` as its own. A place that was taken back, or stands on the other side of the same card, is a `CONFLICT`.
   - A `contradicts` link is a contradiction (03 §3.6). One that is explained or withdrawn stays so; the answer names it under `settled_before`.
   - For `same` / `refines`, any `links` in the decision are inserted with `from_card = target` (e.g. the new citation's card also contradicts another card).
4. Insert `dedup_decisions` row with `result_card`.
5. If the citation's `person_id` is set, ensure a `person_appearances` row (`role = speaker_role`) exists for (person, content): `confirmed` with proof or a decision (03 §5), else `needs_review` with a question in the review list. The card is stored in any case. After a "not the same person" the citation names nobody.

### 3.3 Merges and retirements (skill `fsh-improve`, `kb card merge|retire`)

- `merge --from A --into B`: snapshot both; move A's citations to B (`UPDATE card_citations SET card_id = B` — skip rows that would violate the UNIQUE key and record them in the result); repoint `card_links` (drop self-links); `A.status = 'merged', A.merged_into = B`; union aliases/entities/terms into B; raise B to the evidence of A and of its strongest live quote (`CNF-R7`).
  Refused while a contradiction stands between A and B.
- `retire --id A`: snapshot; `status = 'retired'`; citations stay (history).
- `quote ID --withdraw|--restore|--evidence|--stance`: snapshot, change the citation from today on. A correction may raise the card (`CNF-R7`), and the card that it was merged into; a quote that is taken back never lowers it. An active card without a live quote is suspended (`retired` and an open row in `card_suspensions`), and comes back with one (`CNF-R4`).
- `undo --history-id H`: restore snapshot H (fields only; citations moved by merge are moved back using the snapshot's `citation_ids`). The evidence level of the snapshot comes back, too; a quote that a decision has stored stays, so the next decision for the card, or a correction of one of its quotes, raises it again.

### 3.4 Leases: who works on what (`fsh/core/runs.py`, migration `010`)

`kb queue next` and `kb content claim` hand work out as a **lease**: 30 minutes, with a number that only grows for that item. The table `leases` holds the newest one of each item; `explore_queue.status = 'in_progress'` and `contents.process_status = 'processing'` stay the word for "being worked on". Nothing runs in the background: whether a lease has ended is decided when somebody asks, in the same `BEGIN IMMEDIATE` transaction that writes the new one.

| Rule | | Allowed | Refused |
|---|---|---|---|
| `QUE-R1` | an item is handed out when it waits and is due, or when its lease has ended | lease from 12:00:00, asked at 12:30:00: lease 2 | asked at 12:29:59: not handed out |
| `QUE-R2` | only the newest lease may renew, finish, fail or defer an item; any other call gets `CONFLICT` and changes nothing | lease 2 finishes | lease 1 finishes after that |
| `QUE-R3` | an item is handed out at most 5 times, then it is `failed` and listed | hand-out 5 | hand-out 6 |
| `QUE-R4` | while workers ask, every item ends as done, failed or skipped, also when each worker crashes once | crash 12:00, handed out again 12:30 | held the next day |
| `QUE-R5` | finishing a lease twice counts once: the second call gets the same answer | same answer, count 1 | count 2 |

- **The same for contents.** "Item" is a queue item or a content.
- **Renewing.** Every write of segments, translations, cards, citations or decisions with `--run R` gives all that run R holds 30 minutes from now, in the same transaction. A write that is rolled back renews nothing, and neither does the write of another run.
- **Which lease.** `--lease N`, else the newest one of the caller's run. A lease that `queue next` gave without a run is held by its number.
- **Late but first.** A holder whose 30 minutes are over may still finish and renew as long as nobody else was given the item.
- **Same answer.** The same lease with the same result gets the stored answer again and writes nothing; with another result it gets `CONFLICT`. A checkpoint (`content done` below the last segment) can be repeated.
- **The count of five** goes on when an item is deferred or given back by its holder (`--status pending`). It begins anew with new work: `pending` by hand, new segments on a processed content, `content claim --reprocess`. The item that nobody finished gets `failed` when it is asked for a sixth time; the reason stands in `last_error` or `process_error`. An item of a source whose day is used up is not handed out and not counted.
- **By hand** `skipped` and `pending` (queue) and `link-duplicate` (content) are open to every run for what nobody holds. A lease that had only run out is over then.
- **The clock.** A lease that ends more than 30 minutes from now was given by a clock that was ahead: when somebody asks, it is cut to 30 minutes from now, and `not_before` likewise. A clock set back gives nobody a second lease.
- **Before migration `010`** nothing said who worked on what: an `in_progress` item or `processing` content without a row in `leases` counts as ended, and its old `attempts` do not count.

`logic.json` holds the rules with their tests; `logic/tla/Leases.tla` is the model, and recorded runs of the real code are checked against it.

### 3.5 Merge of two people and its undo (`fsh/core/person_merge.py`, migration `012`)

One `BEGIN IMMEDIATE` transaction: check (both active, no "not the same person" of the owner between them, proof when an agent asks), write the merge with the key of every row that moves, change `person_id` of these rows and nothing else in them, set `status = 'merged'` and `merged_into`. The undo follows each row from the newest merge back to this one, moves it when it is still where the merges have put it, and opens the questions again that were decided meanwhile. Rules: 03 §5.4.

### 3.6 `forget` (`fsh/core/forget.py`, ADR-012)

1. One transaction: collect what goes (`reach`), delete the rows, suspend the cards without a quote (`status = 'retired'` and an open row in `card_suspensions`), go through every text column (`COLUMNS`: `free`, `row`, `clear`, `term`, `kept`, `fixed`), write the marks and the note `forget_work`.
2. Delete the files, build the word indexes again, `VACUUM`, empty the log.
3. Search the bytes of the database, `-wal`, `-shm` and `-journal`. Something is left: `CONFLICT`, and the same command goes on at step 2. Nothing is left: delete the note, `done = 1`.

Every way in asks `forget` first: `add_content`, `upsert_source`, the readers before and after they fetch, search and list answers, `queue add`, `seen`, `person upsert|match`, accounts and links. The answer is `GONE` (exit 5), or the part is left out.

### 3.7 Support and contradictions (`fsh/core/support.py`, `fsh/core/contradictions.py`, migration `013`)

`support(citations, contradictions, day)` is pure; `of_cards(conn, cards, day)` reads the rows for it. Triggers write `quote_states` when a citation is stored, moved, corrected, taken back or brought back, when its card changes its kind, and when it is settled or doubted that its person speaks in its text. `card_citations.person_id` is only the claimed speaker: the quote counts for them when `person_appearances` has a `confirmed` row for them and the text, or, when no row names them for the text, one for its source (view `quote_now`; merged records are one person). All others count together as one. A merge of two people writes nothing there. A row is never older than the one before it, so a clock that is set back changes no day that is over. The links `contradicts` in `card_links` are derived: one for each contradiction that is not withdrawn, between the cards both sides are now. `kb run start` turns contradictions that are open for 14 days into gaps. Rules: 03 §3.6.

---

## 4. Retention

- Never delete: `contents`, `content_segments`, `card_citations`, `quote_states`, `contradiction_moves`, `dedup_decisions`, `card_history`, `agent_runs`. The one exception is `fsh forget` (§3.6).
- May prune: `data/audio/` files older than 30 days whose content is `processed`; `budget_usage` rows older than 7 days; `data/work/<run_id>/` older than 90 days (`kb prune --dry-run` first).

---

## 5. Migration `003_v2_schema` (from the current v1 database)

### 5.1 Runner changes (`fsh/core/migrations.py`)

- Discover `migrations/NNN_name.sql` **and** `migrations/NNN_name.py`. A `.py` migration defines `def up(conn: sqlite3.Connection) -> None`.
- Before applying any pending migration: `kb backup` to `data/backups/knowledge-<UTC>-pre-NNN.db` (SQLite backup API). Abort if the backup fails.
- Each migration runs in one transaction with `PRAGMA foreign_keys = OFF` during the migration and `PRAGMA foreign_key_check` before commit (fail on any violation).
- Record in `schema_migrations(version, name, applied_at)` (existing table).
- Note: in the current DB, `persons`, `person_appearances`, `market_ideas`, `person_skills`, `vector_embeddings` exist without a migration file. `003` must check existence with `sqlite_master` before touching each table.

### 5.2 Current v1 data (snapshot 2026-10-28)

| Table | Rows | Notes |
|---|---|---|
| `contents` | 5636 | youtube 5608 (≈5572 catalog-only, no text), x 11, arxiv 10, annas_archive 3, medium 2, reddit 2 |
| `users` | 22 | channel/profile registry; some bad rows (`x_x_trader` title is an unrelated Zhihu page; `UC_lewis_kelly_8` is not a real channel id) |
| `hypotheses` | 66 | legacy ideas with timestamps |
| `persons` | 9 | keep |
| `person_appearances` | 18 | keep, remap ids |
| `skills` | 22 | registry of the folders being removed |
| `market_ideas`, `person_skills`, `vector_embeddings` | 0 | drop |
| transcript files | `data/transcripts/<videoId>.json` = `{"metadata": {…}, "transcript": [{"start", "duration", "text"}]}` |

### 5.3 Steps of `003_v2_schema.py`

1. Abort with a clear error if `market_ideas`, `person_skills` or `vector_embeddings` has rows (they are expected to be empty).
2. Rename v1 tables: `contents → legacy_contents`, `users → legacy_users`, `hypotheses → legacy_hypotheses`, `skills → legacy_skills`, `persons → legacy_persons`, `person_appearances → legacy_person_appearances`. Drop `market_ideas`, `market_ideas_fts*`, `person_skills`, `person_skills_fts*`, `vector_embeddings`.
3. Execute `003_v2_schema.sql` (all DDL in §2).
4. Insert one `agent_runs` row: `skill='migration', harness='manual', goal='003_v2_schema'`; use its id as `run_id` below.
5. `legacy_persons → persons` (copy columns; `visibility='public'`).
6. `legacy_users → sources`:
   | legacy row | source id | kind |
   |---|---|---|
   | platform `youtube`, id matches `^UC[0-9A-Za-z_-]{22}$` | `youtube:channel:<id>` | channel |
   | platform `youtube`, other id | `youtube:handle:<handle without @, lowercase>`, `status='needs_review'` | handle |
   | id `x_<h>` | `x:user:<h>` | user |
   | id `reddit_<u>` | `reddit:user:<u lowercase>` | user |
   | id `medium_<u>` | `medium:user:<u>` | user |
   | `annas_archive`, `arxiv_org`, `system` | no source | — |
   | `x_x_trader` | `x:user:x_trader`, `status='needs_review'`, note "title looks unrelated" | user |
   Keep `title = name`, `url = profile_url`. Write a mapping table `legacy_id_map(kind, old_id, new_id)`.
7. `legacy_contents → contents`:
   | legacy id pattern | new id | content_type |
   |---|---|---|
   | youtube 11-char id | `youtube:<id>` | legacy `content_type` (default `video`) |
   | `reddit_<x>` | `reddit:<x>` | thread |
   | `x_<n>` | `x:<n>` | post |
   | `medium_<slug>` | `medium:<slug>` | article |
   | `arxiv_<a>_<b>` | `arxiv:<a>.<b>` | paper |
   | `aa_<n>` | `book:aa-<n>`, `process_status='needs_review'` (not an md5) | book |
   Map `user_id` via `legacy_id_map` to `source_id`; `published_date → published_at`; `duration → duration_sec`; `view_count → metrics_json.views`; keep `description`, `summary`.
   Segments:
   - if `transcript_path` file exists: load `transcript[]`, merge consecutive entries into windows of ≤ 45 s and ≤ 600 chars → segments `kind='transcript'`, `locator={start_sec,end_sec}` (rounded to 0.01).
   - else if `raw_text` is non-empty: split on blank lines into paragraphs (merge paragraphs < 80 chars with the next) → `kind='paragraph'`, `locator={para: i}`.
   - else: no segments, `process_status='metadata_only'`.
   - Rows with raw_text ≤ 150 chars (stubs) → `process_status='needs_review'`.
   `content_hash` computed as in §3.1. Write mapping rows into `legacy_id_map`.
8. `legacy_person_appearances → person_appearances`: map `content_id` (via `legacy_id_map`, NULL if unmapped) and `platform_id → source_id`; role `archive` stays `archive`; for every `handle_or_name`, insert `person_aliases(alias_key, alias, platform, person_id)` (ignore conflicts). Set `sources.person_id` for `role='owner'`.
9. Keep `legacy_hypotheses` and `legacy_skills` unchanged for Phase 2 (the agent converts hypotheses into cards; see `08-phases.md`). They are dropped by migration `005` after conversion.
10. `PRAGMA foreign_key_check`; commit. Print a summary (counts per mapping, rows flagged `needs_review`).

### 5.4 Migration acceptance tests

- A fixture DB built from the v1 DDL with the sample rows of §5.2 migrates without error.
- `contents` count = legacy count; every `youtube:` id has 11-char suffix; `metadata_only` count equals legacy rows without text.
- A content with `data/transcripts/<id>.json` has transcript segments whose concatenated text equals the legacy transcript text (after `clean_text`).
- `persons` = 9 rows; aliases contain `qullamaggie` for `kristjan-qullamaggie`.
- Running the migration twice is a no-op (runner skips applied versions).
- A pre-migration backup file exists.

---

## 6. `kb` CLI Reference

`fsh kb <group> <command> …`, or `fsh <group> <command> …`. What an agent outside a session gets of each: 04 §9. All output uses the envelope. `W` = write command, requires `--run`.

### 6.1 Admin
| Command | Data returned |
|---|---|
| `kb init` | creates DB, runs migrations → `{applied: [...]}` |
| `kb migrate [--dry-run]` | `{pending: [...], applied: [...]}` |
| `kb backup [--to PATH]` | `{path}` |
| `kb doctor` | `{sqlite_version, integrity, fts_integrity: {table: ok}, orphans: {...}, warnings}` |
| `kb stats` | counts per table and status, cards by category, top persons, open gaps, queue by status, sessions summary |
| `kb prune [--dry-run]` | files/rows to prune (§4) |

### 6.2 Runs, lessons, feedback
| Command | |
|---|---|
| `kb run start --skill S --goal G --harness H --model M [--parent RUN]` | `{run_id}` |
| `kb run end --run R --outcome O [--stats JSON] [--errors JSON]` | `{run_id}` |
| `kb run list [--skill] [--since] [--limit]` | runs |
| `kb lesson add --skill S --kind K --observation T [--evidence] [--proposal]` W | `{lesson_id}` |
| `kb lesson list [--status open] [--skill]` / `kb lesson update ID --status --ref` W | |
| `kb feedback add --target-type T --target-id ID --rating -1|0|1 [--comment]` | `{feedback_id}` |
| `kb feedback list [--status open]` / `kb feedback handle ID` W | |

### 6.3 Sources and contents
| Command | |
|---|---|
| `kb source upsert --file F` W (a `person_id` counts with proof or a decision, else `owner.review_id` in the answer) / `kb source get ID` / `kb source list [--platform] [--person] [--status]` | |
| `kb source cursor ID --set CURSOR` W | |
| `kb content add --file F|-` W | `{id, status: created|updated|duplicate, segments_added, duplicate_of}` |
| `kb content get ID [--meta-only]` | content row + segment count |
| `kb content view ID [--from-seq A] [--to-seq B]` | `{text}` rendered for the agent (03 §1.2) |
| `kb content chunks ID [--max-chars 12000] [--overlap 2]` | `[{chunk, from_seq, to_seq, chars}]` starting at `processed_upto_seq + 1` |
| `kb content list [--status] [--platform] [--source] [--person] [--limit]` | `lease_until` while a run works on it |
| `kb content claim ID [--reprocess]` W | a lease (§3.4): sets `processing`, answers `lease` and `lease_until`; `CONFLICT` while another run holds it |
| `kb content done ID --upto-seq N --cards N [--transformer kt-X.Y] [--lease N]` W | the holder only; sets `processed`, or keeps `processing` and renews the lease if more segments remain |
| `kb content fail ID --error TEXT [--lease N]` W | the holder only; sets `failed` |
| `kb content link-duplicate ID --of OTHER` W | `CONFLICT` while another run holds it |
| `kb content search "<text>" [--platform] [--person] [--content ID] [--limit 20]` | segment hits with `content_id, seq, locator, snippet` (segments_fts) |

### 6.4 Vocabulary
| Command | |
|---|---|
| `kb vocab lookup "<phrase>" [--limit 5]` | `[{term, label, facet, aliases, broader, match: exact_term|exact_alias|label|fts}]` |
| `kb vocab add --file F` W | array of `{term,label,facet,aliases,broader,definition}`; rejects existing terms and aliases already owned by another term |
| `kb vocab update TERM --file F` W / `kb vocab merge --from A --into B` W | merge rewrites `terms_json` of all cards (FTS triggers reindex) |
| `kb vocab list [--facet]` / `kb vocab export --out F` | |

### 6.5 Cards
| Command | |
|---|---|
| `kb card validate --file F` | `{valid: [i…], errors: [{index, details:[…]}]}` |
| `kb card candidates --file F [--index I] [--limit 10]` | `[{index, candidates: [{card, citations: [≤2], stats, support, score_debug}]}]` |
| `kb card commit --file F [--legacy]` W | `[{index, status: committed|already_committed|error, decision, result_card, error?}]`; `--legacy` (Phase 2 only) allows `segment_seq: null` with `quote_verified = 0` when the content has no segments |
| `kb card search --query-card F [--limit 30]` / `kb card search --text "<q>"` | ranked cards with stats, support and top citations |
| `kb card get ID [--citations] [--links] [--history] [--why] [--as-of DAY]` | `support: {value, for, against, people_for, people_against}`; `--why`: the chain of each quote; `--as-of`: the support at the end of that day (UTC) |
| `kb card quote ID --withdraw\|--restore\|--evidence L\|--stance S --reason R` W | `ID`: the citation; from today on (§3.3) |
| `kb card list [--person] [--category] [--status] [--since] [--limit]` | |
| `kb card update ID --file PATCH --reason R` W | snapshot + patch (allowed fields: 03 §3.4 + `kind`,`category`,`domain`,`claim`,`subject`) |
| `kb card merge --from A --into B --reason R` W / `kb card retire ID --reason R` W / `kb card undo --history-id H` W | |
| `kb citation attribute ID --person P --role R --confidence C` W | fixes speaker attribution |
| `kb graph <card\|person\|term\|content>:<id> [--depth 1\|2] [--limit 500] [--from D] [--to D]` | `{nodes: [{id, type, label, value}], edges: [{a, b, kind, n, since}], cut, total}`, and `more: true` when there are more than the 5,000 that `total` counts (03 §4.3) |
| `kb timeline <node>` | `{node, months: [{month, for, against, support}]}`; for a person, term or text `cards` and `changed` instead of `support` (03 §4.3) |

### 6.6 Persons and person skills
| Command | |
|---|---|
| `kb person candidates [--name] [--handle] [--platform] [--context TEXT] [--content ID]` | `[{person, score, reasons, against?}]` (03 §5) |
| `kb person match --file F|--content ID [--create]` W | per mention `{status: linked|review|new|no_person, person_id?, proof?, review_id?, candidates?}` (03 §5.1) |
| `kb person upsert --file F [--update]` W | person.schema.json; `created` (with the id given out, and `same_name`), `exists` (proof: nothing changed), `unchanged` (the same call again), `updated`; `CONFLICT` when the data tie somebody to a known person (`PPL-R11`): only the user makes that record, in a terminal; a file is stored whole or not at all |
| `kb person alias add --person P --alias A [--platform X] [--reason R --quote Q --ground G [--in ID]]` W | an account without proof waits, with quote and ground as a proposal |
| `kb person appearance add --file F` W / `kb person link add --file F` W | confirmed with proof, else `needs_review`; `evidence`, `quote` (`quote_in`) and `ground` make it a proposal |
| `kb review list --type person [--status open|owner|settled] [--limit] [--after]` | the questions, best hints first, with candidates, up to 3 texts (`title`, `around`, `topics`, `others`), the cards that wait, and with `owner` what an agent proposed |
| `kb review decide ID --as same|not-same|new|no-person|owner|reopen [--person P] --ground G --reason R --quote Q [--in ID] [--record F]` or `--file F` W | `by: owner` when typed in a terminal, else `agent`: a proposal, or a `new` that takes effect (`PPL-R6`, 03 §5.2); `CONFLICT` against a decision that holds |
| `kb review list --type contradiction [--status open\|explained\|withdrawn\|any]` | both cards with their support, the oldest first |
| `kb review decide ID --type contradiction --as explained\|withdrawn\|open --reason R [--when-a C --when-b C]` W | `CONFLICT` for any other move (`CNF-R6`), and for an agent when the owner has decided |
| `kb person get ID` / `kb person list [--needs-review]` / `kb person cards ID [--category]` | |
| `kb person merge --from A --into B` W / `--undo N` W | every row of A belongs to B, and back; `merge_id`, `moved`, `kept`; an agent needs proof, else `CONFLICT`; without `--by agent` in a terminal the owner decides (03 §5.4) |
| `kb person merges [--person P] [--limit]` | the merges with their numbers |
| `fsh forget content:ID|person:ID` | the owner in a terminal; deletes for good (§3.6, ADR-012) |
| `kb skill upsert --file F` W | person_skill.schema.json |
| `kb skill get PERSON [--skill-name] [--category] [--render markdown]` / `kb skill list` | |

### 6.7 Exploration
| Command | |
|---|---|
| `kb queue add --target T --target-kind K [--platform] [--action] --origin O [--origin-ref] [--reason] [--priority]` W (or `--file` array) | duplicates are ignored (UNIQUE) and returned as `existing` |
| `kb queue next [--limit 5] [--platform] [--run R]` | leases (§3.4): marks returned items `in_progress`, answers `lease` and `lease_until`; skips `not_before` in future and platforms with exhausted budget. Without a run only `--lease` ends the item |
| `kb queue update ID --status S [--error] [--retry-after SEC] [--lease N]` W | the holder sets any status but `in_progress`; by hand only `skipped` and `pending`, and only what nobody holds |
| `kb queue list [--status]` / `kb queue remove ID` W | `lease`, and `lease_until` while somebody has it / `CONFLICT` while another run holds it |
| `kb gap add --query Q [--query-card F] --verdict V` W | increments `asked_count` if the same normalized query is open |
| `kb gap list [--status open]` / `kb gap update ID --status S [--filled-by 1,2]` W | |
| `kb history pending [--limit 200]` / `kb history mark URL… --triage T` W | |
| `kb decision list [--since] [--reviewed none]` / `kb decision review ID --verdict agreed|overturned [--note]` W | |

---

## 7. Migrations 004 and 005 (Phase 9)

| Table / column | Purpose | Spec |
|---|---|---|
| `embeddings(kind, ref, model, dim, text_hash, vector, created_at)` PK `(kind, ref, model)` | float32 vectors of cards, segments, persons, rulebook sections, per model | 10 |
| `segment_translations(content_id, seq, source_lang, text_en, run_id, created_at)` | English text of non-English segments (written by the agent) | 10 |
| `seen_items(key, platform, kind, url, title, source_id, status, note, times_seen, first_seen, last_seen, run_id)` | every item an explorer looked at; `status` ∈ seen, queued, fetched, skipped, failed | 11 |
| `person_images(id, person_id, kind, platform, source_url, path, sha256, mime, width, height, bytes, fetched_at, run_id)` unique `(person_id, sha256)` | stored pictures | 12 |
| `persons.avatar_path`, `avatar_sha256`, `avatar_mime`, `avatar_fetched_at` | primary picture | 12 |
| `sources.avatar_url`, `avatar_path`, `avatar_sha256` | icon of a channel / subreddit / profile | 12 |

Migration `008` (FSH-03) keeps search fast at full size:

| Table / column | Purpose | Spec |
|---|---|---|
| `embeddings.seq` | number of the last write of this row, set by triggers whichever code writes; a card that is no longer active keeps its row with an empty vector | 10 |
| `vector_log(seq, mark, kind, ref, model)` | one row per number with a random `mark`, so that a reader knows whether it has seen this very history; `kind`, `ref`, `model` name a row that went away | 10 |
| `common_words(word, segments, upto_id, counted_at)` | in how many segments a common word is; the row `''` holds the number of all segments | 03 |

Migration `010` (FSH-07): `leases(kind, ref, number, hand_outs, run_id, ends_at, result, answer_json)` PK `(kind, ref)`, the newest lease of each queue item and content (§3.4). It adds this table and its index and changes no row.

`contents.language` (existing column) is now decided by an agent, in a session, per content or per source. Migration `006` (not written) will drop the `legacy_*` tables once the user approved the legacy conversion (09 §3).

Migration `011` (FSH-08) holds who is meant (03 §5). It adds these tables and changes no row and no column of an older one; the links from before that have only a name as evidence, or no reason, get a question, and an old `rejected` becomes a "not the same person".

| Table | Purpose |
|---|---|
| `mentions(id, content_id, subject, role, said_json, status, person_id, proof, run_id)` unique `(content_id, subject)` | one person as a source names them, and why they are linked |
| `mention_keys(key, mention_id)`, `page_accounts(key, content_id)`, `name_words(word, person_id, name)` | by which account, id or name a mention, a page or a person is found |
| `person_reviews(id, kind, subject, source, said_json, candidates_json, why, points, status)`, `person_review_keys` | the review list: one question for each account, id, or name in its source |
| `person_decisions(id, review_id, answer, person_id, reason, quote, by, run_id, created_at, removed_at)` | every decision; never deleted, taken back only with `removed_at`: when the owner decides otherwise, or removes the link, account or appearance that it gave |
| `person_names(person_id, name)` | a name that `person_aliases` already holds for somebody else |
| `person_calls(call, person_id)` | the call that made a person, so that it makes no second one |

Migration `012` (FSH-09) adds these tables and changes no row. A merge from before it has no record and cannot be undone.

| Table | Purpose |
|---|---|
| `person_merges(id, src, dst, by, why, src_updated_at, last_decision, run_id, created_at, undone_at, undone_by)` | each merge of two people (§3.5) |
| `person_merge_rows(merge_id, tab, key, back)` | the rows that it moved |
| `forgotten(mark, kind, done, at)`, `forget_salt`, `forget_work(mark, work_json)` | the marks of what was forgotten, and the note of an unfinished `forget` (§3.6) |
| `card_suspensions(id, card_id, why, suspended_at, ended_at)` | from when to when a card without a quote is suspended |

Migration `016` (FSH-19) adds `browser_texts(content_id, site, steps_version, session, read_at)`: for each text that the browser has read its site, the version of the steps (0: the general rule for every page; 1 to 999: the page of steps that came with fsh; from 1,000: marks that were learned on this computer, a number made from the marks, so that none ever means two sets) and the session, which migration 019 fills. The row goes with its text, also by `fsh forget`. It is newer than `017`: a database that has `017` gets it as well, once.

Migration `019` (FSH-27) adds `agent_sessions`: one row for each locked session (04 §9) with its run, its kind (`read`, `cards`; `fsh site learn` is a `read` that stores nothing, and its task says so), the site or the text, the task of the caller, the program with version and model, the version of the instructions, begin, end, `result`, `stopped` and the counts of items, calls, refused calls and stopped requests. It holds no word of a page. `fsh forget` empties the id of a forgotten text and takes it out of the task; the rest of the row stays.

Migration `020` (FSH-14) adds `skill_versions(skill, version, state, pages_json, since, last_run, why, by)`: each version of the pages that a session follows, with the pages themselves (04 §9.1); an index allows one `active` row for each skill. `card_citations.skill_version` and `person_decisions.skill_version` name the version that brought a quote or an answer, or `by-hand`. `person_skills.with_words` is 1 for a rulebook that repeats five or more words in a row of a text behind it, or whose Markdown does: an agent does not see such a rulebook. `shown_ids(id, shown)` holds the neutral form of an old id that says something to a machine. `agent_sessions.kind` also takes `people`, `judge` and `learn`, and `result` `answers`, `no_answers` and `verdict`. The step looks at every stored rulebook and id once.

Migration `021` (FSH-15) adds `mistakes`: one row for each mistake that the owner has named for a changed version (06 §2.4), with its skill and number, the two versions, its random name in `uses.json` (`token`), what a session was given (`given_json`), the key of the owner (`key_json`), the program, the model, the run, and how many of the runs of each version ended and repaired it. Locked for an agent (`LCK-R1`); `fsh forget` of the text or the person takes the row away. It changes no older row.

Migration `022` (FSH-16) adds what 06 §2.5 needs, and changes no older row: `samples` (when, why, from how many and up to which decision a sample was drawn), `sample_cards` (its cards, each with a drawn number, the decision that made it, and whether the owner gets it), `sample_answers` (who, what, why, seconds; none is ever changed), `sample_questions` (people who come before the owner again), `judged_from` (from which answer on a version counts that the owner has let go on), `take_backs` and `take_back_rows` (what a take-back has changed, for its undo), `worked_texts` (the texts in the order in which sessions have worked through them, and whether each brought a new card), `source_pauses` and `learn_tries`. A question of an agent in SQL reaches none of the first four, `take_back_rows`, `worked_texts` and `source_pauses` (`SMP-R2`, `LCK-R1`); `fsh forget` of a text takes its rows in `sample_cards`, `sample_answers` and `worked_texts` along.

Migration `017` (FSH-23) adds three columns to `person_decisions` and changes no row. `proposed` (`same`, `new`, `not_same`, `no_person`): what an agent proposed; such a row has `by = 'agent'` and `answer = 'owner'`, and `person_id` is whom it means. `ground`: the word of the page for reviewers that settles it. `seconds`: how long the question stood before the owner in `fsh persons review`, at most 300; only there the agent's answer is hidden, so only a row with it is a case for the audit. The numbers 014 to 016 belong to other packages.
