-- 019: the locked sessions in which an agent program reads a page or a stored text (FSH-27): who read what, with which program, and how it ended.
-- `fsh/agent/loop.py` writes it. A new table; no row changes. It needs nothing of 016 or 017 and may come after either.
CREATE TABLE agent_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    kind TEXT NOT NULL CHECK (kind IN ('read','cards')),
    site TEXT,                             -- of a reading session: its name in config/sources.yaml
    content_id TEXT REFERENCES contents(id) ON DELETE SET NULL,  -- of a card session
    task TEXT,                             -- what the caller asked for; never a word of a page
    program TEXT NOT NULL,
    program_version TEXT NOT NULL,
    model TEXT NOT NULL,                   -- 'default': the one that the program takes by itself
    prompt_version TEXT NOT NULL,          -- the first letters of the hash of the instructions
    started_at TEXT NOT NULL,
    finished_at TEXT,
    result TEXT CHECK (result IN ('found','nothing_new','not_readable','cards','no_cards')),
    stopped TEXT,                          -- the code of what ended it before `done`
    items INTEGER NOT NULL DEFAULT 0,      -- texts or cards that were new
    calls INTEGER NOT NULL DEFAULT 0,
    refused INTEGER NOT NULL DEFAULT 0,    -- calls that did nothing
    blocked INTEGER NOT NULL DEFAULT 0     -- requests of the page that were stopped
);
CREATE INDEX idx_agent_sessions_content ON agent_sessions (content_id);
