-- 011: who is meant (FSH-08): the mentions that sources state, the questions about them, and the decisions with their reasons.
-- Only new tables: no row and no column of an older table changes. `fsh/core/persons.py` reads and writes them, `fsh/core/evidence.py` judges.

-- One person as a source names them (contract C5), once for each content. Several mentions of one account in a content are one row.
CREATE TABLE mentions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id TEXT NOT NULL REFERENCES contents(id),
    subject    TEXT NOT NULL,                      -- the strongest key of `evidence.keys`
    role       TEXT NOT NULL,                      -- account, author, host, guest, filer, speaker
    said_json  TEXT NOT NULL CHECK (json_valid(said_json)),
    status     TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','linked','review','no_person')),
    person_id  TEXT REFERENCES persons(id),        -- of `linked`; follow `persons.merged_into`
    proof      TEXT,                               -- why it is linked
    run_id     INTEGER REFERENCES agent_runs(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (content_id, subject),
    CHECK ((status = 'linked') = (person_id IS NOT NULL))
);
CREATE INDEX idx_mentions_person ON mentions(person_id) WHERE person_id IS NOT NULL;
CREATE TABLE mention_keys (                        -- `id x 42`, `handle x name`, `orcid …`, `called ada example`
    key        TEXT NOT NULL,
    mention_id INTEGER NOT NULL REFERENCES mentions(id),
    PRIMARY KEY (key, mention_id)
) WITHOUT ROWID;
CREATE TABLE page_accounts (                       -- the accounts to which a stored page links
    key        TEXT NOT NULL,                      -- `handle x name`
    content_id TEXT NOT NULL REFERENCES contents(id),
    PRIMARY KEY (key, content_id)
) WITHOUT ROWID;

-- The review list: one question for each account, id or name in its source, however many texts it has.
CREATE TABLE person_reviews (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    kind            TEXT NOT NULL CHECK (kind IN ('mention','appearance','link')),
    subject         TEXT NOT NULL,                 -- of a mention: its strongest key; else the id of the row in person_appearances or person_links
    source          TEXT,                          -- where a name without an account counts
    said_json       TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(said_json)),
    candidates_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(candidates_json)),  -- as they were shown, best first
    why             TEXT,
    points          INTEGER NOT NULL DEFAULT 0,    -- of the best candidate; 1000 more with proof
    status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','owner','settled')),  -- owner: the agent could not settle it
    run_id          INTEGER REFERENCES agent_runs(id),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (kind, subject)
);
CREATE INDEX idx_person_reviews_best ON person_reviews(status, points DESC, id);
CREATE TABLE person_review_keys (
    key       TEXT NOT NULL,
    review_id INTEGER NOT NULL REFERENCES person_reviews(id),
    PRIMARY KEY (key, review_id)
) WITHOUT ROWID;

-- Never deleted. "Not the same person" holds until a human removes it (PPL-R2): then `removed_at` is set.
CREATE TABLE person_decisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id  INTEGER NOT NULL REFERENCES person_reviews(id),
    answer     TEXT NOT NULL CHECK (answer IN ('same','new','not_same','no_person','owner')),
    person_id  TEXT,                               -- of same, new and not_same; it may be merged or removed later
    reason     TEXT NOT NULL CHECK (TRIM(reason) <> ''),
    quote      TEXT NOT NULL,
    by         TEXT NOT NULL CHECK (by IN ('agent','owner')),  -- owner: typed in a terminal
    run_id     INTEGER REFERENCES agent_runs(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    removed_at TEXT
);
CREATE INDEX idx_person_decisions_review ON person_decisions(review_id);
CREATE INDEX idx_person_decisions_person ON person_decisions(person_id) WHERE person_id IS NOT NULL;

-- `person_aliases` holds a name for one person only; a second person of that name has it here.
CREATE TABLE person_names (
    person_id TEXT NOT NULL REFERENCES persons(id),
    name      TEXT NOT NULL,
    PRIMARY KEY (person_id, name)
) WITHOUT ROWID;
-- By which word of a name a person is found, for the names that are not in `persons_fts`: those above, and those that a linked text gives them.
-- It only finds; what counts as a name of theirs is read from the other tables.
CREATE TABLE name_words (
    word      TEXT NOT NULL,
    person_id TEXT NOT NULL REFERENCES persons(id),
    name      TEXT NOT NULL,
    PRIMARY KEY (word, person_id, name)
) WITHOUT ROWID;
-- The call that made a person, so that the same call again makes no second one.
CREATE TABLE person_calls (
    call      TEXT PRIMARY KEY,                    -- SHA-256 of its JSON
    person_id TEXT NOT NULL REFERENCES persons(id)
) WITHOUT ROWID;

-- Old links that nothing but a name speaks for, or that nobody has given a reason for, wait in the list. The links themselves stay as they are.
INSERT INTO person_reviews (kind, subject, why, points)
SELECT 'appearance', CAST(id AS TEXT), 'an old link without proof: ' || COALESCE(NULLIF(TRIM(evidence), ''), 'no reason is stored'), CASE WHEN evidence LIKE '%name%' THEN 20 ELSE 0 END
FROM person_appearances
WHERE match_status = 'needs_review'
   OR match_status = 'confirmed' AND (evidence IS NULL OR TRIM(evidence) IN ('', 'card citation')
      OR evidence LIKE '%name%' AND evidence NOT LIKE '%http%' AND evidence NOT LIKE '%orcid%' AND evidence NOT LIKE '%account%' AND evidence NOT LIKE '%link%' AND evidence NOT LIKE '%bio%')
ORDER BY id;
INSERT INTO person_reviews (kind, subject, why, points)
SELECT 'link', CAST(id AS TEXT), 'an old link without proof: ' || COALESCE(NULLIF(TRIM(evidence), ''), 'no reason is stored'), CASE WHEN evidence LIKE '%name%' THEN 20 ELSE 0 END
FROM person_links
WHERE match_status = 'needs_review'
   OR match_status = 'confirmed' AND (evidence IS NULL OR TRIM(evidence) = ''
      OR evidence LIKE '%name%' AND evidence NOT LIKE '%http%' AND evidence NOT LIKE '%orcid%' AND evidence NOT LIKE '%account%' AND evidence NOT LIKE '%link%' AND evidence NOT LIKE '%bio%')
ORDER BY id;
-- An old `rejected` is a "not the same person" and holds like a new one. A duplicate that `person merge` left behind is none.
INSERT INTO person_reviews (kind, subject, why, status)
SELECT 'appearance', CAST(id AS TEXT), 'rejected before this list was there', 'settled' FROM person_appearances WHERE match_status = 'rejected' AND COALESCE(evidence, '') NOT LIKE '%[merged duplicate]' ORDER BY id;
INSERT INTO person_reviews (kind, subject, why, status)
SELECT 'link', CAST(id AS TEXT), 'rejected before this list was there', 'settled' FROM person_links WHERE match_status = 'rejected' ORDER BY id;
INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by)
SELECT r.id, 'not_same', a.person_id, 'rejected before this list was there', COALESCE(a.evidence, ''), 'agent' FROM person_reviews r JOIN person_appearances a ON a.id = CAST(r.subject AS INTEGER)
WHERE r.kind = 'appearance' AND r.status = 'settled' ORDER BY r.id;
INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by)
SELECT r.id, 'not_same', l.person_id, 'rejected before this list was there', COALESCE(l.evidence, ''), 'agent' FROM person_reviews r JOIN person_links l ON l.id = CAST(r.subject AS INTEGER)
WHERE r.kind = 'link' AND r.status = 'settled' ORDER BY r.id;
