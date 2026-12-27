-- 016: what the browser has read (FSH-19): for each text its site, the version of the steps and the session. `fsh/core/content.py` writes it (`add_read`).
-- A new table; no row changes. A database that has migration 017 already gets it, too: nothing here depends on the order.
CREATE TABLE browser_texts (
    content_id TEXT PRIMARY KEY REFERENCES contents(id) ON DELETE CASCADE,
    site TEXT NOT NULL,                    -- its name in config/sources.yaml, or the host that the user has added
    steps_version INTEGER NOT NULL,        -- 0: the general rule for every page
    session INTEGER,                       -- the session of an agent (migration 019); NULL: read without one
    read_at TEXT NOT NULL
);
CREATE INDEX idx_browser_texts_site ON browser_texts (site);
