-- 022: samples of the cards, what stops a version, what takes its cards back, and sources that bring nothing (FSH-16). New tables and two indexes; no row changes.
-- None of them holds a word of a text. The name of an author on a site is the one word from outside.

-- A sample is drawn once, and stored before anybody sees a card of it (SMP-R1).
CREATE TABLE samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill TEXT NOT NULL CHECK (skill IN ('fsh-cards','fsh-people')),
    version TEXT,                          -- of a sample of cards; answers about people are drawn over all versions
    why TEXT NOT NULL CHECK (why IN ('cards','days','week')),  -- 100 new cards, 7 days, or a new week
    among INTEGER NOT NULL,                -- from so many it was drawn
    upto INTEGER NOT NULL,                 -- the last decision that was there: the next sample is drawn from later ones
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    drawn_at TEXT NOT NULL
);
CREATE INDEX idx_samples_skill ON samples (skill, id);
CREATE TABLE sample_cards (
    number INTEGER PRIMARY KEY,            -- drawn as well: it says nothing about the card, its age or its sample
    sample_id INTEGER NOT NULL REFERENCES samples(id),
    decision_id INTEGER NOT NULL UNIQUE REFERENCES dedup_decisions(id),  -- it holds the card as the version made it
    for_owner INTEGER NOT NULL DEFAULT 0 CHECK (for_owner IN (0,1))
);
CREATE INDEX idx_sample_cards_sample ON sample_cards (sample_id);
-- Of the same judge the last answer about a card counts. None is ever changed.
CREATE TABLE sample_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,  -- the order in which the cards were judged
    number INTEGER NOT NULL REFERENCES sample_cards(number) ON DELETE CASCADE,
    by TEXT NOT NULL CHECK (by IN ('agent','owner')),  -- owner: typed in a terminal
    answer TEXT NOT NULL CHECK (answer IN ('right','unclear','wrong')),
    cause TEXT CHECK (cause IN ('quote','condition','person','worthless')),
    seconds INTEGER CHECK (seconds BETWEEN 0 AND 300),  -- how long the card stood before the owner
    skill_version TEXT,                    -- of the page that a judge followed
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    CHECK ((answer = 'wrong') = (cause IS NOT NULL))
);
CREATE INDEX idx_sample_answers_number ON sample_answers (number, by, id);
-- What an agent has settled about people, and the owner is asked again.
CREATE TABLE sample_questions (
    decision_id INTEGER PRIMARY KEY REFERENCES person_decisions(id) ON DELETE CASCADE,
    sample_id INTEGER NOT NULL REFERENCES samples(id)
);
CREATE INDEX idx_sample_questions_sample ON sample_questions (sample_id);
-- The owner has let a version go on that was frozen: only what is judged after this answer counts for it.
CREATE TABLE judged_from (
    skill TEXT NOT NULL,
    version TEXT NOT NULL,
    after INTEGER NOT NULL,                -- a number of `sample_answers`; for fsh-people one of `person_decisions`
    at TEXT NOT NULL,
    PRIMARY KEY (skill, version)
);

-- What a take-back has changed, so that an undo brings back this and nothing else (DRF-R2).
CREATE TABLE take_backs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill TEXT NOT NULL CHECK (skill IN ('fsh-cards','fsh-read')),
    site TEXT,                             -- of fsh-read: whose steps
    version TEXT NOT NULL,
    quotes INTEGER NOT NULL DEFAULT 0,
    cards INTEGER NOT NULL DEFAULT 0,      -- that were suspended
    at TEXT NOT NULL,
    undone_at TEXT,
    CHECK ((skill = 'fsh-read') = (site IS NOT NULL))
);
CREATE TABLE take_back_rows (
    take_back_id INTEGER NOT NULL REFERENCES take_backs(id),
    tab TEXT NOT NULL CHECK (tab IN ('card_citations','knowledge_cards')),
    key INTEGER NOT NULL,
    state INTEGER,                         -- of a quote: the row of `quote_states` that says it is taken back
    before TEXT,                           -- of a card: when it had changed before
    after TEXT NOT NULL,                   -- when a quote was taken back; of a card when it was suspended
    PRIMARY KEY (take_back_id, tab, key)
) WITHOUT ROWID;

-- The texts that a session has worked through, in this order (DRF-R3). A copy does not stand here, nor one that failed.
CREATE TABLE worked_texts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id TEXT NOT NULL REFERENCES contents(id) ON DELETE CASCADE,
    source_id TEXT REFERENCES sources(id) ON DELETE CASCADE,  -- its source, or
    site TEXT,                             -- for a text that the browser has read the site and the author there
    author TEXT,
    new_card INTEGER NOT NULL CHECK (new_card IN (0,1)),
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    at TEXT NOT NULL,
    CHECK ((site IS NULL) = (author IS NULL) AND (site IS NULL) <> (source_id IS NULL))
);
CREATE INDEX idx_worked_texts_content ON worked_texts (content_id);
CREATE INDEX idx_worked_texts_source ON worked_texts (source_id, id) WHERE source_id IS NOT NULL;
CREATE INDEX idx_worked_texts_author ON worked_texts (site, author, id) WHERE site IS NOT NULL;
CREATE TABLE source_pauses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT REFERENCES sources(id) ON DELETE CASCADE,
    site TEXT,
    author TEXT,
    texts INTEGER NOT NULL,                -- so many in a row brought no new card
    paused_at TEXT NOT NULL,
    resumed_at TEXT,
    resumed_by TEXT CHECK (resumed_by IN ('agent','owner')),
    resumed_after INTEGER,                 -- the count starts again behind this number of `worked_texts`
    CHECK ((site IS NULL) = (author IS NULL) AND (site IS NULL) <> (source_id IS NULL)),
    CHECK ((resumed_at IS NULL) = (resumed_by IS NULL) AND (resumed_at IS NULL) = (resumed_after IS NULL))
);
CREATE UNIQUE INDEX one_pause_of_a_source ON source_pauses (source_id) WHERE resumed_at IS NULL AND source_id IS NOT NULL;
CREATE UNIQUE INDEX one_pause_of_an_author ON source_pauses (site, author) WHERE resumed_at IS NULL AND site IS NOT NULL;

-- When the loop has begun to learn the steps of a site: once a day, also when that broke off.
CREATE TABLE learn_tries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site TEXT NOT NULL,
    begun_at TEXT NOT NULL,
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL
);
CREATE INDEX idx_learn_tries_site ON learn_tries (site, id);

CREATE INDEX idx_dedup_version ON dedup_decisions (transformer_version, decision, id);
CREATE INDEX idx_citations_version ON card_citations (skill_version, card_id);
