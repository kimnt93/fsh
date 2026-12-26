-- 012: merges that can be undone, and what `fsh forget` leaves (FSH-09). Only new tables: no row and no column of an older table changes.
-- `fsh/core/person_merge.py` and `fsh/core/forget.py` read and write them.

-- One merge of two people. A merge from before this migration has no row here and cannot be undone.
CREATE TABLE person_merges (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    src            TEXT NOT NULL REFERENCES persons(id),   -- who was merged
    dst            TEXT NOT NULL REFERENCES persons(id),   -- into whom
    by             TEXT NOT NULL CHECK (by IN ('agent','owner')),  -- owner: typed in a terminal
    why            TEXT NOT NULL,                          -- the proof, or that the owner has typed it
    src_updated_at TEXT NOT NULL,                          -- given back by the undo
    last_decision  INTEGER NOT NULL,                       -- in person_decisions: a later one was made while the two were one
    run_id         INTEGER REFERENCES agent_runs(id),
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    undone_at      TEXT,
    undone_by      TEXT CHECK (undone_by IN ('agent','owner')),
    CHECK (src <> dst)
);
CREATE UNIQUE INDEX idx_person_merges_src ON person_merges(src) WHERE undone_at IS NULL;  -- nobody is merged into two people

-- The rows that a merge has moved. `key` is a JSON list: the primary key of the row without the person.
CREATE TABLE person_merge_rows (
    merge_id INTEGER NOT NULL REFERENCES person_merges(id),
    tab      TEXT NOT NULL,
    key      TEXT NOT NULL,
    back     INTEGER NOT NULL DEFAULT 0 CHECK (back IN (0, 1)),  -- 1: an undo has taken it out of this merge
    PRIMARY KEY (merge_id, tab, key)
) WITHOUT ROWID;
CREATE INDEX idx_person_merge_rows_key ON person_merge_rows(tab, key);

-- What may not be read again. `mark` is what scrypt makes of an id, an address or a name with the salt below: nobody can turn it back, and testing one
-- guess costs time and memory (the decision record in specs/README.md says what somebody with this file can still find out).
CREATE TABLE forgotten (
    mark TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('content','person')),
    done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),  -- 0: out of the tables, but bytes may be left in the file
    at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
) WITHOUT ROWID;
CREATE TABLE forget_salt (one INTEGER PRIMARY KEY CHECK (one = 1), salt BLOB NOT NULL);
INSERT INTO forget_salt (one, salt) VALUES (1, randomblob(16));
CREATE TABLE forget_work (                               -- what an interrupted `forget` still has to do; empty after it
    mark      TEXT PRIMARY KEY REFERENCES forgotten(mark),
    work_json TEXT NOT NULL CHECK (json_valid(work_json))
) WITHOUT ROWID;

-- A card without a quote that counts. Its status is `retired`, so nothing finds it, until it has one again.
CREATE TABLE card_suspensions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id      INTEGER NOT NULL REFERENCES knowledge_cards(id),
    why          TEXT NOT NULL,
    suspended_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    ended_at     TEXT
);
CREATE UNIQUE INDEX idx_card_suspensions_card ON card_suspensions(card_id) WHERE ended_at IS NULL;
