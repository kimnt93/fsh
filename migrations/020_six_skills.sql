-- 020: the instructions of the sessions have versions, and the lock holds for every stored text (FSH-14). `020_six_skills.py` runs this file and looks at the
-- rulebooks and ids that are there already.

-- One row for each version of the pages that a session follows. The store keeps the pages: a page that changes on the disk changes no session (VER-R1).
CREATE TABLE skill_versions (
    skill TEXT NOT NULL,
    version TEXT NOT NULL,                 -- the first 12 characters of a SHA-256 over the pages
    state TEXT NOT NULL CHECK (state IN ('draft','active','retired','frozen')),
    pages_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(pages_json)),  -- name -> text; empty for a version from before this table
    since TEXT NOT NULL,                   -- when it came into this state
    last_run INTEGER,                      -- the newest run at the moment when it was retired: a run up to this one may still end (SKL-R9)
    why TEXT NOT NULL,
    by TEXT NOT NULL CHECK (by IN ('fsh','owner','gate')),
    PRIMARY KEY (skill, version)
);
CREATE UNIQUE INDEX one_active_version ON skill_versions (skill) WHERE state = 'active';  -- SKL-R8

-- Which version of the instructions brought a quote or an answer; `by-hand`: a person typed the command, without a session.
ALTER TABLE card_citations ADD COLUMN skill_version TEXT;
ALTER TABLE person_decisions ADD COLUMN skill_version TEXT;
UPDATE card_citations SET skill_version = COALESCE(
    (SELECT d.transformer_version FROM dedup_decisions d WHERE d.result_card = card_citations.card_id AND json_extract(d.new_card_json, '$.citation.content_id') = card_citations.content_id ORDER BY d.id LIMIT 1),
    (SELECT k.transformer_version FROM knowledge_cards k WHERE k.id = card_citations.card_id));
INSERT INTO skill_versions (skill, version, state, since, why, by)
    SELECT 'fsh-cards', v, 'retired', MIN(at), 'it made cards before versions were kept', 'fsh'
    FROM (SELECT transformer_version AS v, created_at AS at FROM knowledge_cards UNION ALL SELECT transformer_version, created_at FROM dedup_decisions
          UNION ALL SELECT prompt_version, started_at FROM agent_sessions WHERE kind = 'cards') WHERE v IS NOT NULL GROUP BY v;
INSERT INTO skill_versions (skill, version, state, since, why, by)
    SELECT 'fsh-read', prompt_version, 'retired', MIN(started_at), 'it read pages before versions were kept', 'fsh' FROM agent_sessions WHERE kind = 'read' GROUP BY prompt_version;

-- A rulebook that repeats words of the texts behind it is not for an agent outside a session (LCK-R1).
ALTER TABLE person_skills ADD COLUMN with_words INTEGER NOT NULL DEFAULT 0 CHECK (with_words IN (0,1));

-- An id from before this migration that says something to a machine. An agent sees the other one, and may use it.
CREATE TABLE shown_ids (
    id TEXT PRIMARY KEY,
    shown TEXT NOT NULL UNIQUE
) WITHOUT ROWID;

-- The sessions for people, for the judge of a new version and for the pages of a site. SQLite changes a list of allowed words only with a new table.
CREATE TABLE new_agent_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    kind TEXT NOT NULL CHECK (kind IN ('read','cards','people','judge','learn')),
    site TEXT,                             -- of a session that reads or learns: its name in config/sources.yaml
    content_id TEXT REFERENCES contents(id) ON DELETE SET NULL,  -- of a card session
    task TEXT,                             -- what the caller asked for; never a word of a page
    program TEXT NOT NULL,
    program_version TEXT NOT NULL,
    model TEXT NOT NULL,                   -- 'default': the one that the program takes by itself
    prompt_version TEXT NOT NULL,          -- the version of the skill whose page it follows (`skill_versions`)
    started_at TEXT NOT NULL,
    finished_at TEXT,
    result TEXT CHECK (result IN ('found','nothing_new','not_readable','cards','no_cards','answers','no_answers','verdict')),
    stopped TEXT,                          -- the code of what ended it before `done`
    items INTEGER NOT NULL DEFAULT 0,      -- texts, cards or answers that were new
    calls INTEGER NOT NULL DEFAULT 0,
    refused INTEGER NOT NULL DEFAULT 0,    -- calls that did nothing
    blocked INTEGER NOT NULL DEFAULT 0     -- requests of the page that were stopped
);
INSERT INTO new_agent_sessions SELECT * FROM agent_sessions;
DELETE FROM sqlite_sequence WHERE name = 'new_agent_sessions';
INSERT INTO sqlite_sequence (name, seq) SELECT 'new_agent_sessions', seq FROM sqlite_sequence WHERE name = 'agent_sessions' AND seq IS NOT NULL;  -- no number is given twice
DROP TABLE agent_sessions;
ALTER TABLE new_agent_sessions RENAME TO agent_sessions;
CREATE INDEX idx_agent_sessions_content ON agent_sessions (content_id);
