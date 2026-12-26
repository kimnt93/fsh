-- 010: leases (FSH-07): the right of one run to work on a queue item or on a content for 30 minutes.

-- One row per item that was ever handed out: its newest lease (`fsh/core/runs.py` decides, `QUE-R1` to `QUE-R5` in logic.json).
-- An item that is `in_progress`, or a content that is `processing`, without a row here is from before this migration: its lease has ended.
-- Times are UTC with whole seconds, `2026-12-25T10:00:00Z`, so that they compare as text.
CREATE TABLE leases (
    kind        TEXT NOT NULL CHECK (kind IN ('queue', 'content')),
    ref         TEXT NOT NULL,                      -- explore_queue.id or contents.id
    number      INTEGER NOT NULL CHECK (number > 0),        -- only grows, for the whole life of the item
    hand_outs   INTEGER NOT NULL CHECK (hand_outs >= 0),    -- since the count began: at most 5
    run_id      INTEGER REFERENCES agent_runs(id),  -- the holder; NULL: whoever knows the number
    ends_at     TEXT NOT NULL,
    result      TEXT,                               -- what ended it: done, failed, …; NULL: nothing yet
    answer_json TEXT CHECK (answer_json IS NULL OR json_valid(answer_json)),  -- given again when the same lease finishes twice
    PRIMARY KEY (kind, ref)
) WITHOUT ROWID;
CREATE INDEX idx_leases_run ON leases(run_id) WHERE result IS NULL;
