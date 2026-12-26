-- 013: what the support of a card is worked out from (FSH-12, ADR-013): the day and the strength of each quote, quotes that are taken back or reject the
-- claim, and contradictions with their states. The number itself is stored nowhere. `fsh/core/support.py` and `fsh/core/contradictions.py` read this.
-- SQLite cannot change a CHECK, so `card_citations` and `dedup_decisions` are written anew, every row with its id and its values.

DROP VIEW card_stats;
DROP VIEW person_stats;

-- 1. Quotes
CREATE TEMP TABLE old_citations AS SELECT * FROM card_citations;
CREATE TEMP TABLE old_numbers AS SELECT name, seq FROM sqlite_sequence WHERE name IN ('card_citations', 'dedup_decisions');
DROP TABLE card_citations;
CREATE TABLE card_citations (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id                INTEGER NOT NULL REFERENCES knowledge_cards(id),
    content_id             TEXT NOT NULL REFERENCES contents(id),
    segment_seq            INTEGER,
    locator_json           TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(locator_json)),
    person_id              TEXT REFERENCES persons(id),
    author_handle          TEXT,
    speaker_role           TEXT CHECK (speaker_role IN ('owner','guest','host','co_host','author','co_author',
                                                        'commenter','member','unknown')),
    attribution_confidence REAL NOT NULL DEFAULT 1.0,
    quote                  TEXT NOT NULL,
    quote_verified         INTEGER NOT NULL DEFAULT 1,
    stance                 TEXT NOT NULL DEFAULT 'supports' CHECK (stance IN ('supports','refines','disputes')),
    run_id                 INTEGER REFERENCES agent_runs(id),
    added_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    evidence_level         TEXT NOT NULL DEFAULT 'claimed' CHECK (evidence_level IN ('anecdotal','claimed','backtested','audited')),  -- of this quote
    said_on                TEXT NOT NULL DEFAULT (date('now')),  -- the last day (UTC) on which it can have been said
    withdrawn_at           TEXT,                                 -- taken back; a quote is never deleted but by `fsh forget`
    UNIQUE (card_id, content_id, segment_seq)
);
-- A quote from before this migration weighs at most "claimed". Its day: that of the text, in UTC; with only a month or a year the last day of it; never
-- after the day it was stored, which is also the day of a quote without any. `SAID_ON` in `fsh/core/cards.py` says the same.
INSERT INTO card_citations
SELECT o.*, CASE WHEN k.evidence_level = 'anecdotal' THEN 'anecdotal' ELSE 'claimed' END,
       MIN(date(o.added_at), COALESCE(CASE
           WHEN c.published_at GLOB '[12][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*' THEN COALESCE(date(c.published_at), date(substr(c.published_at, 1, 10)))
           WHEN c.published_at GLOB '[12][0-9][0-9][0-9]-[0-9][0-9]' THEN date(c.published_at || '-01', '+1 month', '-1 day')
           WHEN c.published_at GLOB '[12][0-9][0-9][0-9]' THEN c.published_at || '-12-31' END, date(o.added_at))),
       NULL
FROM old_citations o JOIN knowledge_cards k ON k.id = o.card_id LEFT JOIN contents c ON c.id = o.content_id ORDER BY o.id;
DROP TABLE old_citations;
-- `fsh graph` reads some thousand quotes from the first and the last of these alone, without the rows with their texts.
CREATE INDEX idx_citations_card        ON card_citations(card_id, withdrawn_at, stance, said_on, content_id, person_id);
CREATE INDEX idx_citations_person      ON card_citations(person_id);
CREATE INDEX idx_citations_content     ON card_citations(content_id);
CREATE INDEX idx_citations_person_card ON card_citations(person_id, card_id, withdrawn_at, stance, said_on, content_id);

CREATE TRIGGER citations_fts_ai AFTER INSERT ON card_citations BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid = NEW.card_id;
  INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
  SELECT k.id, k.subject, k.claim,
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.terms_json)), ''),
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.entities_json)), ''),
    COALESCE((SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id), '')
  FROM knowledge_cards k WHERE k.id = NEW.card_id;
END;
CREATE TRIGGER citations_fts_au AFTER UPDATE OF card_id, quote ON card_citations BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid IN (OLD.card_id, NEW.card_id);
  INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
  SELECT k.id, k.subject, k.claim,
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.terms_json)), ''),
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.entities_json)), ''),
    COALESCE((SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id), '')
  FROM knowledge_cards k WHERE k.id IN (OLD.card_id, NEW.card_id);
END;

-- The quotes that say what the card says: neither taken back nor against it.
CREATE VIEW card_backing AS SELECT * FROM card_citations WHERE withdrawn_at IS NULL AND stance <> 'disputes';

-- 2. What the store knew about a quote from which day on. Triggers write it, so no command can forget to. Only the undo of a
-- merge corrects whom a row names, and `forget` takes the name out; nothing else changes a row (CNF-R5).
CREATE TABLE quote_states (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    citation_id    INTEGER NOT NULL REFERENCES card_citations(id),
    at             TEXT NOT NULL,
    said_on        TEXT NOT NULL,
    person_id      TEXT,             -- as it was; read through `persons.merged_into`. NULL: nobody, or the link of the text to the person is not confirmed
    stance         TEXT NOT NULL,
    evidence_level TEXT NOT NULL,
    kind           TEXT NOT NULL,    -- of the card: it decides how the weight falls with age
    live           INTEGER NOT NULL CHECK (live IN (0, 1))
);
CREATE INDEX idx_quote_states_citation ON quote_states(citation_id, id, person_id);
CREATE INDEX idx_quote_states_doubt ON quote_states(citation_id) WHERE person_id IS NULL;  -- few, so a quote is soon found not to be among them
INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
SELECT c.id, c.added_at, c.said_on, CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE c.person_id END,
       c.stance, c.evidence_level, k.kind, 1 FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id ORDER BY c.id;

CREATE TRIGGER quote_states_ai AFTER INSERT ON card_citations BEGIN
  INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
  SELECT NEW.id, NEW.added_at, NEW.said_on, CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = NEW.person_id AND a.content_id = NEW.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = NEW.person_id AND a.content_id = NEW.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE NEW.person_id END,
         NEW.stance, NEW.evidence_level, k.kind, NEW.withdrawn_at IS NULL FROM knowledge_cards k WHERE k.id = NEW.card_id;
END;
-- A merge of two people and its undo write nothing here: whom an old row means is read through `persons.merged_into`. A clock that was set back changes no
-- day that is over: a row is never older than the one before it.
CREATE TRIGGER quote_states_au AFTER UPDATE OF card_id, person_id, stance, evidence_level, said_on, withdrawn_at ON card_citations
WHEN NOT (OLD.person_id IS NOT NEW.person_id AND OLD.card_id = NEW.card_id AND OLD.stance = NEW.stance AND OLD.evidence_level = NEW.evidence_level
          AND OLD.said_on = NEW.said_on AND OLD.withdrawn_at IS NEW.withdrawn_at
          AND EXISTS (SELECT 1 FROM person_merges m WHERE m.undone_at IS NULL AND m.src IN (OLD.person_id, NEW.person_id) AND m.dst IN (OLD.person_id, NEW.person_id)))
BEGIN
  INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
  SELECT NEW.id, MAX(strftime('%Y-%m-%dT%H:%M:%SZ','now'), COALESCE((SELECT at FROM quote_states WHERE citation_id = NEW.id ORDER BY id DESC LIMIT 1), '')),
         NEW.said_on, CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = NEW.person_id AND a.content_id = NEW.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = NEW.person_id AND a.content_id = NEW.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE NEW.person_id END,
         NEW.stance, NEW.evidence_level, k.kind, NEW.withdrawn_at IS NULL FROM knowledge_cards k WHERE k.id = NEW.card_id;
END;
CREATE TRIGGER quote_states_kind AFTER UPDATE OF kind ON knowledge_cards WHEN OLD.kind <> NEW.kind BEGIN
  INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
  SELECT c.id, MAX(strftime('%Y-%m-%dT%H:%M:%SZ','now'), COALESCE((SELECT at FROM quote_states WHERE citation_id = c.id ORDER BY id DESC LIMIT 1), '')),
         c.said_on, CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE c.person_id END,
         c.stance, c.evidence_level, NEW.kind, c.withdrawn_at IS NULL FROM card_citations c WHERE c.card_id = NEW.id ORDER BY c.id;
END;
-- The link of a text to a person is settled, or doubted again: from now on its quotes count for that person, or for nobody in particular.
CREATE TRIGGER quote_states_link_ai AFTER INSERT ON person_appearances WHEN NEW.content_id IS NOT NULL BEGIN
  INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
  SELECT c.id, MAX(strftime('%Y-%m-%dT%H:%M:%SZ','now'), s.at), c.said_on, CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE c.person_id END,
         c.stance, c.evidence_level, k.kind, c.withdrawn_at IS NULL
  FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id JOIN quote_states s ON s.id = (SELECT MAX(id) FROM quote_states WHERE citation_id = c.id)
  WHERE c.content_id = NEW.content_id AND c.person_id = NEW.person_id AND s.person_id IS NOT CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE c.person_id END;
END;
CREATE TRIGGER quote_states_link_au AFTER UPDATE OF match_status ON person_appearances WHEN NEW.content_id IS NOT NULL AND OLD.match_status <> NEW.match_status BEGIN
  INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
  SELECT c.id, MAX(strftime('%Y-%m-%dT%H:%M:%SZ','now'), s.at), c.said_on, CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE c.person_id END,
         c.stance, c.evidence_level, k.kind, c.withdrawn_at IS NULL
  FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id JOIN quote_states s ON s.id = (SELECT MAX(id) FROM quote_states WHERE citation_id = c.id)
  WHERE c.content_id = NEW.content_id AND c.person_id = NEW.person_id AND s.person_id IS NOT CASE WHEN EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id)
                        AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = c.person_id AND a.content_id = c.content_id AND a.match_status = 'confirmed')
                   THEN NULL ELSE c.person_id END;
END;

-- 3. Contradictions. The links with the relation `contradicts` in `card_links` are those that are not withdrawn.
CREATE TABLE contradictions (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    card_a INTEGER NOT NULL REFERENCES knowledge_cards(id),
    card_b INTEGER NOT NULL REFERENCES knowledge_cards(id),
    CHECK (card_a < card_b),
    UNIQUE (card_a, card_b)
);
CREATE INDEX idx_contradictions_b ON contradictions(card_b, card_a);
CREATE TABLE contradiction_moves (   -- the last one is the state now
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    contradiction_id INTEGER NOT NULL REFERENCES contradictions(id),
    state            TEXT NOT NULL CHECK (state IN ('open','explained','withdrawn')),
    by               TEXT NOT NULL CHECK (by IN ('agent','owner')),   -- owner: typed in a terminal
    reason           TEXT NOT NULL,
    when_a           TEXT,           -- explained: the condition under which each card is right; it stands on the card, too
    when_b           TEXT,
    added            INTEGER NOT NULL DEFAULT 0 CHECK (added BETWEEN 0 AND 3),  -- 1: this move put it on card a, 2: on card b
    gap_id           INTEGER REFERENCES knowledge_gaps(id),           -- open for 14 days: the question it became
    run_id           INTEGER REFERENCES agent_runs(id),
    at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX idx_contradiction_moves ON contradiction_moves(contradiction_id, id);
INSERT INTO contradictions (card_a, card_b)
SELECT DISTINCT MIN(from_card, to_card), MAX(from_card, to_card) FROM card_links WHERE relation = 'contradicts' ORDER BY 1, 2;
INSERT INTO contradiction_moves (contradiction_id, state, by, reason, run_id, at)
SELECT x.id, 'open', 'agent', COALESCE(l.rationale, 'linked before contradictions had a state'), l.run_id, MIN(l.created_at)
FROM contradictions x JOIN card_links l ON l.relation = 'contradicts' AND MIN(l.from_card, l.to_card) = x.card_a AND MAX(l.from_card, l.to_card) = x.card_b GROUP BY x.id ORDER BY x.id;
CREATE INDEX idx_cards_merged_into ON knowledge_cards(merged_into) WHERE merged_into IS NOT NULL;
-- For `fsh graph` (FSH-13): which cards are no longer active, who was merged, and the links from both ends, each without the rows.
CREATE INDEX idx_cards_gone ON knowledge_cards(id) WHERE status <> 'active';
CREATE INDEX idx_persons_merged_into ON persons(merged_into) WHERE merged_into IS NOT NULL;
CREATE INDEX idx_links_from ON card_links(from_card, to_card, relation, created_at);
DROP INDEX IF EXISTS idx_links_to;
CREATE INDEX idx_links_to ON card_links(to_card, from_card, relation, created_at);

-- 4. Decisions: `disputes`, and an index to find those of a card
CREATE TEMP TABLE old_decisions AS SELECT * FROM dedup_decisions;
DROP TABLE dedup_decisions;
CREATE TABLE dedup_decisions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint        TEXT NOT NULL UNIQUE,
    new_card_json      TEXT NOT NULL CHECK (json_valid(new_card_json)),
    candidate_ids_json TEXT NOT NULL CHECK (json_valid(candidate_ids_json)),
    decision           TEXT NOT NULL CHECK (decision IN ('same','refines','related','contradicts','new','disputes')),
    target_card        INTEGER REFERENCES knowledge_cards(id),
    result_card        INTEGER NOT NULL REFERENCES knowledge_cards(id),
    rationale          TEXT NOT NULL,
    produced_by        TEXT NOT NULL,
    run_id             INTEGER REFERENCES agent_runs(id),
    reviewed           TEXT CHECK (reviewed IN ('agreed','overturned')),
    review_note        TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    transformer_version TEXT                               -- of the skill that wrote the card; NULL: decided before this migration
);
INSERT INTO dedup_decisions SELECT *, NULL FROM old_decisions ORDER BY id;
DROP TABLE old_decisions;
CREATE INDEX idx_decisions_result ON dedup_decisions(result_card);
DELETE FROM sqlite_sequence WHERE name IN (SELECT name FROM old_numbers);
INSERT INTO sqlite_sequence (name, seq) SELECT name, seq FROM old_numbers;
DROP TABLE old_numbers;

-- 5. The counts: who says what the card says, and the contradictions that are open
CREATE VIEW card_stats AS
SELECT k.id AS card_id,
       (SELECT COUNT(*) FROM card_backing c WHERE c.card_id = k.id)                     AS citations,
       (SELECT COUNT(DISTINCT c.person_id) FROM card_backing c WHERE c.card_id = k.id)  AS persons,
       (SELECT COUNT(DISTINCT c.content_id) FROM card_backing c WHERE c.card_id = k.id) AS contents,
       (WITH RECURSIVE family(id) AS (SELECT k.id UNION SELECT m.id FROM family f JOIN knowledge_cards m ON m.merged_into = f.id)
        SELECT COUNT(*) FROM (SELECT x.id, x.card_b AS other FROM family f JOIN contradictions x ON x.card_a = f.id
                              UNION SELECT x.id, x.card_a FROM family f JOIN contradictions x ON x.card_b = f.id) x
        WHERE x.other NOT IN (SELECT id FROM family)
          AND (SELECT state FROM contradiction_moves WHERE contradiction_id = x.id ORDER BY id DESC LIMIT 1) = 'open') AS contradictions
FROM knowledge_cards k;
CREATE VIEW person_stats AS
SELECT p.id AS person_id,
       (SELECT COUNT(DISTINCT card_id) FROM card_backing WHERE person_id = p.id) AS cards,
       (SELECT COUNT(*) FROM person_appearances WHERE person_id = p.id AND match_status = 'confirmed') AS appearances,
       (SELECT COUNT(*) FROM sources WHERE person_id = p.id) AS sources
FROM persons p WHERE p.status = 'active';
