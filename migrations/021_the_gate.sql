-- 021: the mistakes that the gate of a changed skill lets both versions repeat (FSH-15, contract C20). A new table; no row changes.

-- One row for a mistake and a changed version that has tried it. The text or the question and the key of the owner stand here and nowhere else (CAS-R2).
CREATE TABLE mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill TEXT NOT NULL CHECK (skill IN ('fsh-cards','fsh-people')),
    number INTEGER NOT NULL,               -- the question about a person, or the card
    version TEXT NOT NULL,                 -- the changed one
    old_version TEXT NOT NULL,             -- the one that it is compared with
    cause TEXT NOT NULL,                   -- a choice from a list, never a word of the text
    token TEXT NOT NULL UNIQUE,            -- drawn; `uses.json` counts the named mistakes by it (GAT-R10)
    given_json TEXT NOT NULL CHECK (json_valid(given_json)),  -- what a session gets of it, without any answer
    key_json TEXT NOT NULL CHECK (json_valid(key_json)),      -- what would have been right, from the owner
    program TEXT NOT NULL,
    model TEXT NOT NULL,
    run_id INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    old_runs INTEGER NOT NULL DEFAULT 0,   -- runs of each version that came to their end, and how many repaired it
    old_solved INTEGER NOT NULL DEFAULT 0,
    new_runs INTEGER NOT NULL DEFAULT 0,
    new_solved INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL,
    UNIQUE (skill, number, version)
);
