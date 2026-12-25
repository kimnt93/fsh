-- 008: search at full size (FSH-03): the change counter of the vectors, the list of common words, two indexes.

-- Change counter. Each write of a vector gets the next number in `embeddings.seq`, in the same transaction and whichever code writes it:
-- the triggers below take the number, and SQLite lets one writer in at a time, so numbers are neither shared nor out of order.
-- Rows from before this migration keep 0. A card that is no longer active keeps its row with an empty vector.
ALTER TABLE embeddings ADD COLUMN seq INTEGER NOT NULL DEFAULT 0;
CREATE INDEX idx_embeddings_seq  ON embeddings(model, kind, seq);
CREATE INDEX idx_embeddings_live ON embeddings(model, kind) WHERE length(vector) > 0;

-- One row per number. `mark` is random: a reader that finds its last number with the same mark knows that it has seen this very history,
-- and one that does not (a restored backup, another file, a transaction rolled back) loads everything again.
-- `kind`, `ref` and `model` are set when the number stands for a row that went away.
CREATE TABLE vector_log (
    seq   INTEGER PRIMARY KEY AUTOINCREMENT,
    mark  INTEGER NOT NULL,
    kind  TEXT,
    ref   TEXT,
    model TEXT
);
INSERT INTO vector_log (mark) VALUES (random());

CREATE TRIGGER embeddings_seq_ai AFTER INSERT ON embeddings BEGIN
  INSERT INTO vector_log (mark) VALUES (random());
  UPDATE embeddings SET seq = (SELECT MAX(seq) FROM vector_log) WHERE kind = NEW.kind AND ref = NEW.ref AND model = NEW.model;
END;
CREATE TRIGGER embeddings_seq_au AFTER UPDATE OF kind, ref, model, dim, text_hash, vector ON embeddings BEGIN
  INSERT INTO vector_log (mark, kind, ref, model) SELECT random(), OLD.kind, OLD.ref, OLD.model
    WHERE OLD.kind <> NEW.kind OR OLD.ref <> NEW.ref OR OLD.model <> NEW.model;
  INSERT INTO vector_log (mark) VALUES (random());
  UPDATE embeddings SET seq = (SELECT MAX(seq) FROM vector_log) WHERE kind = NEW.kind AND ref = NEW.ref AND model = NEW.model;
END;
CREATE TRIGGER embeddings_seq_ad AFTER DELETE ON embeddings BEGIN
  INSERT INTO vector_log (mark, kind, ref, model) VALUES (random(), OLD.kind, OLD.ref, OLD.model);
END;

-- In how many text segments a common word is, counted by `fsh kb embed sync`; the row '' holds the number of all segments.
-- `upto_id` is the last segment counted. Search adds the newer ones, and counts for itself when the list is old or missing.
CREATE TABLE common_words (
    word       TEXT PRIMARY KEY,
    segments   INTEGER NOT NULL,
    upto_id    INTEGER NOT NULL,
    counted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
) WITHOUT ROWID;

-- People with their number of cards, and the links that point to a card.
CREATE INDEX idx_citations_person_card ON card_citations(person_id, card_id);
CREATE INDEX idx_links_to ON card_links(to_card);
