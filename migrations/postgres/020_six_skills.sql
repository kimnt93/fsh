-- 020: the instructions of the sessions have versions, and the lock holds for every stored text (FSH-14). The same as `migrations/020_six_skills.sql`, in the
-- words of PostgreSQL. `020_six_skills.py` runs this file and looks at the rulebooks and ids that are there already.

-- One row for each version of the pages that a session follows. The store keeps the pages: a page that changes on the disk changes no session (VER-R1).
CREATE TABLE skill_versions (
    skill text COLLATE "C" NOT NULL,
    version text COLLATE "C" NOT NULL,
    state text COLLATE "C" NOT NULL CHECK (state IN ('draft','active','retired','frozen')),
    pages_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (pages_json IS JSON),
    since text COLLATE "C" NOT NULL,
    last_run bigint,
    why text COLLATE "C" NOT NULL,
    by text COLLATE "C" NOT NULL CHECK (by IN ('fsh','owner','gate')),
    PRIMARY KEY (skill, version)
);
CREATE UNIQUE INDEX one_active_version ON skill_versions (skill) WHERE state = 'active';  -- SKL-R8

-- Which version of the instructions brought a quote or an answer; `by-hand`: a person typed the command, without a session.
ALTER TABLE card_citations ADD COLUMN skill_version text COLLATE "C";
CREATE OR REPLACE VIEW card_backing AS SELECT * FROM card_citations WHERE withdrawn_at IS NULL AND stance <> 'disputes';  -- a view keeps the columns of the day when it was made
COMMENT ON COLUMN card_backing.skill_version IS 'TEXT';
ALTER TABLE person_decisions ADD COLUMN skill_version text COLLATE "C";
UPDATE card_citations SET skill_version = COALESCE(
    (SELECT d.transformer_version FROM dedup_decisions d WHERE d.result_card = card_citations.card_id AND json_extract(d.new_card_json, '$.citation.content_id') = card_citations.content_id ORDER BY d.id LIMIT 1),
    (SELECT k.transformer_version FROM knowledge_cards k WHERE k.id = card_citations.card_id));
INSERT INTO skill_versions (skill, version, state, since, why, by)
    SELECT 'fsh-cards', v, 'retired', MIN(at), 'it made cards before versions were kept', 'fsh'
    FROM (SELECT transformer_version AS v, created_at AS at FROM knowledge_cards UNION ALL SELECT transformer_version, created_at FROM dedup_decisions
          UNION ALL SELECT prompt_version, started_at FROM agent_sessions WHERE kind = 'cards') x WHERE v IS NOT NULL GROUP BY v;
INSERT INTO skill_versions (skill, version, state, since, why, by)
    SELECT 'fsh-read', prompt_version, 'retired', MIN(started_at), 'it read pages before versions were kept', 'fsh' FROM agent_sessions WHERE kind = 'read' GROUP BY prompt_version;

-- A rulebook that repeats words of the texts behind it is not for an agent outside a session (LCK-R1).
ALTER TABLE person_skills ADD COLUMN with_words bigint NOT NULL DEFAULT 0 CHECK (with_words IN (0,1));

-- An id from before this migration that says something to a machine. An agent sees the other one, and may use it.
CREATE TABLE shown_ids (id text COLLATE "C" PRIMARY KEY, shown text COLLATE "C" NOT NULL UNIQUE);

-- The sessions for people, for the judge of a new version and for the pages of a site.
ALTER TABLE agent_sessions DROP CONSTRAINT agent_sessions_kind_check;
ALTER TABLE agent_sessions ADD CONSTRAINT agent_sessions_kind_check CHECK (kind IN ('read','cards','people','judge','learn'));
ALTER TABLE agent_sessions DROP CONSTRAINT agent_sessions_result_check;
ALTER TABLE agent_sessions ADD CONSTRAINT agent_sessions_result_check CHECK (result IN ('found','nothing_new','not_readable','cards','no_cards','answers','no_answers','verdict'));

-- --- what is said of each new column (`019_start.sql`): how SQLite has it, and that the server keeps no sample of a text

DO $$ DECLARE it record; BEGIN
    FOR it IN SELECT * FROM (VALUES ('skill_versions', 'skill', 'TEXT! 1'), ('skill_versions', 'version', 'TEXT! 2'), ('skill_versions', 'state', 'TEXT!'), ('skill_versions', 'pages_json', 'TEXT!'), ('skill_versions', 'since', 'TEXT!'),
                  ('skill_versions', 'last_run', 'INTEGER'), ('skill_versions', 'why', 'TEXT!'), ('skill_versions', 'by', 'TEXT!'), ('card_citations', 'skill_version', 'TEXT'), ('person_decisions', 'skill_version', 'TEXT'),
                  ('person_skills', 'with_words', 'INTEGER!'), ('shown_ids', 'id', 'TEXT! 1'), ('shown_ids', 'shown', 'TEXT!')) x(tab, col, said) LOOP
        EXECUTE format('COMMENT ON COLUMN %I.%I IS %L', it.tab, it.col, it.said);
        IF it.said LIKE 'TEXT%' AND it.col NOT IN ('state', 'by') THEN EXECUTE format('ALTER TABLE %I ALTER COLUMN %I SET STATISTICS 0', it.tab, it.col); END IF;
    END LOOP; END $$;

-- --- names from outside: those of every text, person and address ------------------------------------------------------------------------
-- `fsh_names` holds the answer of `outside.passes` for each value that may stay. One that is too long for it is hidden.

DROP TRIGGER fsh_names ON contents;
DROP TRIGGER fsh_names ON content_segments;
DROP TRIGGER fsh_names ON card_citations;
DROP TRIGGER fsh_names ON browser_texts;
DROP FUNCTION fsh_names_contents(), fsh_names_segments(), fsh_names_citations(), fsh_names_read();
CREATE OR REPLACE FUNCTION fsh_name(names text[]) RETURNS void LANGUAGE sql SET search_path = fsh, pg_catalog, pg_temp AS $$
    INSERT INTO fsh_names (name) SELECT DISTINCT n FROM unnest(names) n WHERE length(n) <= CASE WHEN n LIKE '{%' THEN 600 WHEN n ILIKE 'http%' THEN 200 ELSE 120 END ON CONFLICT DO NOTHING $$;
CREATE FUNCTION fsh_names_contents() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.title, NEW.author_handle, NEW.url, NEW.process_error]);
    IF TG_OP = 'INSERT' OR NEW.metrics_json IS DISTINCT FROM OLD.metrics_json THEN PERFORM fsh_name(ARRAY(SELECT replace(k, '_', ' ') FROM json_object_keys(CASE WHEN NEW.metrics_json IS JSON OBJECT THEN NEW.metrics_json::json ELSE '{}' END) k)); END IF;
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF title, author_handle, url, process_error, metrics_json ON contents FOR EACH ROW EXECUTE FUNCTION fsh_names_contents();
CREATE FUNCTION fsh_names_content_segments() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.author_handle, NEW.speaker_hint]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF author_handle, speaker_hint ON content_segments FOR EACH ROW EXECUTE FUNCTION fsh_names_content_segments();
CREATE FUNCTION fsh_names_card_citations() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.author_handle]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF author_handle ON card_citations FOR EACH ROW EXECUTE FUNCTION fsh_names_card_citations();
CREATE FUNCTION fsh_names_card_history() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.reason]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF reason ON card_history FOR EACH ROW EXECUTE FUNCTION fsh_names_card_history();
CREATE FUNCTION fsh_names_contradiction_moves() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.reason, NEW.when_a, NEW.when_b]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF reason, when_a, when_b ON contradiction_moves FOR EACH ROW EXECUTE FUNCTION fsh_names_contradiction_moves();
CREATE FUNCTION fsh_names_agent_sessions() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.task]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF task ON agent_sessions FOR EACH ROW EXECUTE FUNCTION fsh_names_agent_sessions();
CREATE FUNCTION fsh_names_feedback() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.comment]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF comment ON feedback FOR EACH ROW EXECUTE FUNCTION fsh_names_feedback();
CREATE FUNCTION fsh_names_explore_queue() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.target, NEW.reason, NEW.last_error]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF target, reason, last_error ON explore_queue FOR EACH ROW EXECUTE FUNCTION fsh_names_explore_queue();
CREATE FUNCTION fsh_names_seen_items() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.url, NEW.title, NEW.note]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF url, title, note ON seen_items FOR EACH ROW EXECUTE FUNCTION fsh_names_seen_items();
CREATE FUNCTION fsh_names_history_entries() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.url, NEW.title]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF url, title ON history_entries FOR EACH ROW EXECUTE FUNCTION fsh_names_history_entries();
CREATE FUNCTION fsh_names_sources() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.url, NEW.title, NEW.avatar_url, NEW.notes, NEW.crawl_cursor]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF url, title, avatar_url, notes, crawl_cursor ON sources FOR EACH ROW EXECUTE FUNCTION fsh_names_sources();
CREATE FUNCTION fsh_names_persons() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.canonical_name, NEW.moniker, NEW.bio, NEW.avatar_url, NEW.affiliation, NEW.homepage, NEW.external_ids]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF canonical_name, moniker, bio, avatar_url, affiliation, homepage, external_ids ON persons FOR EACH ROW EXECUTE FUNCTION fsh_names_persons();
CREATE FUNCTION fsh_names_person_aliases() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.alias_key, NEW.alias]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF alias_key, alias ON person_aliases FOR EACH ROW EXECUTE FUNCTION fsh_names_person_aliases();
CREATE FUNCTION fsh_names_person_names() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.name]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF name ON person_names FOR EACH ROW EXECUTE FUNCTION fsh_names_person_names();
CREATE FUNCTION fsh_names_name_words() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.name]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF name ON name_words FOR EACH ROW EXECUTE FUNCTION fsh_names_name_words();
CREATE FUNCTION fsh_names_person_links() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.url, NEW.handle, NEW.label, NEW.evidence]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF url, handle, label, evidence ON person_links FOR EACH ROW EXECUTE FUNCTION fsh_names_person_links();
CREATE FUNCTION fsh_names_person_appearances() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.evidence]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF evidence ON person_appearances FOR EACH ROW EXECUTE FUNCTION fsh_names_person_appearances();
CREATE FUNCTION fsh_names_person_images() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.source_url]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF source_url ON person_images FOR EACH ROW EXECUTE FUNCTION fsh_names_person_images();
CREATE FUNCTION fsh_names_person_merges() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.why]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF why ON person_merges FOR EACH ROW EXECUTE FUNCTION fsh_names_person_merges();
CREATE FUNCTION fsh_names_mentions() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.subject, NEW.said_json, NEW.proof]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF subject, said_json, proof ON mentions FOR EACH ROW EXECUTE FUNCTION fsh_names_mentions();
CREATE FUNCTION fsh_names_mention_keys() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.key]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF key ON mention_keys FOR EACH ROW EXECUTE FUNCTION fsh_names_mention_keys();
CREATE FUNCTION fsh_names_page_accounts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.key]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF key ON page_accounts FOR EACH ROW EXECUTE FUNCTION fsh_names_page_accounts();
CREATE FUNCTION fsh_names_person_reviews() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.subject, NEW.source, NEW.said_json]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF subject, source, said_json ON person_reviews FOR EACH ROW EXECUTE FUNCTION fsh_names_person_reviews();
CREATE FUNCTION fsh_names_person_review_keys() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.key]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF key ON person_review_keys FOR EACH ROW EXECUTE FUNCTION fsh_names_person_review_keys();
CREATE FUNCTION fsh_names_person_decisions() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.reason]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF reason ON person_decisions FOR EACH ROW EXECUTE FUNCTION fsh_names_person_decisions();
CREATE FUNCTION fsh_names_legacy_contents() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.title, NEW.url]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF title, url ON legacy_contents FOR EACH ROW EXECUTE FUNCTION fsh_names_legacy_contents();
CREATE FUNCTION fsh_names_legacy_users() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.name, NEW.handle, NEW.profile_url]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF name, handle, profile_url ON legacy_users FOR EACH ROW EXECUTE FUNCTION fsh_names_legacy_users();
CREATE FUNCTION fsh_names_person_skills() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.skill_name, NEW.title]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF skill_name, title ON person_skills FOR EACH ROW EXECUTE FUNCTION fsh_names_person_skills();
SELECT fsh_name(ARRAY(
    SELECT title FROM contents UNION
    SELECT author_handle FROM contents UNION
    SELECT url FROM contents UNION
    SELECT process_error FROM contents UNION
    SELECT author_handle FROM content_segments UNION
    SELECT speaker_hint FROM content_segments UNION
    SELECT author_handle FROM card_citations UNION
    SELECT reason FROM card_history UNION
    SELECT reason FROM contradiction_moves UNION
    SELECT when_a FROM contradiction_moves UNION
    SELECT when_b FROM contradiction_moves UNION
    SELECT task FROM agent_sessions UNION
    SELECT comment FROM feedback UNION
    SELECT target FROM explore_queue UNION
    SELECT reason FROM explore_queue UNION
    SELECT last_error FROM explore_queue UNION
    SELECT url FROM seen_items UNION
    SELECT title FROM seen_items UNION
    SELECT note FROM seen_items UNION
    SELECT url FROM history_entries UNION
    SELECT title FROM history_entries UNION
    SELECT url FROM sources UNION
    SELECT title FROM sources UNION
    SELECT avatar_url FROM sources UNION
    SELECT notes FROM sources UNION
    SELECT crawl_cursor FROM sources UNION
    SELECT canonical_name FROM persons UNION
    SELECT moniker FROM persons UNION
    SELECT bio FROM persons UNION
    SELECT avatar_url FROM persons UNION
    SELECT affiliation FROM persons UNION
    SELECT homepage FROM persons UNION
    SELECT external_ids FROM persons UNION
    SELECT alias_key FROM person_aliases UNION
    SELECT alias FROM person_aliases UNION
    SELECT name FROM person_names UNION
    SELECT name FROM name_words UNION
    SELECT url FROM person_links UNION
    SELECT handle FROM person_links UNION
    SELECT label FROM person_links UNION
    SELECT evidence FROM person_links UNION
    SELECT evidence FROM person_appearances UNION
    SELECT source_url FROM person_images UNION
    SELECT why FROM person_merges UNION
    SELECT subject FROM mentions UNION
    SELECT said_json FROM mentions UNION
    SELECT proof FROM mentions UNION
    SELECT key FROM mention_keys UNION
    SELECT key FROM page_accounts UNION
    SELECT subject FROM person_reviews UNION
    SELECT source FROM person_reviews UNION
    SELECT said_json FROM person_reviews UNION
    SELECT key FROM person_review_keys UNION
    SELECT reason FROM person_decisions UNION
    SELECT title FROM legacy_contents UNION
    SELECT url FROM legacy_contents UNION
    SELECT name FROM legacy_users UNION
    SELECT handle FROM legacy_users UNION
    SELECT profile_url FROM legacy_users UNION
    SELECT skill_name FROM person_skills UNION
    SELECT title FROM person_skills
    UNION SELECT replace(k, '_', ' ') FROM contents c, json_object_keys(CASE WHEN c.metrics_json IS JSON OBJECT THEN c.metrics_json::json ELSE '{}' END) k));

-- --- what an agent cannot store ---------------------------------------------------------------------------------------------------------
-- It has read an empty text and would write that back (`outside.WRITES`), and of a person, a source or a link it completes only what it sees (`outside.KEEPS`).

CREATE OR REPLACE FUNCTION fsh_shut() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    RAISE EXCEPTION 'TEXT_LOCKED' USING ERRCODE = 'integrity_constraint_violation'; END $$;
DROP TRIGGER fsh_shut_u ON contents;
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF title, description, url, author_handle, links_json, mentions_json, media_json, metrics_json, extra_json, summary, content_hash ON contents FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
DROP TRIGGER fsh_shut_u ON content_segments;
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF text, seq, locator_json ON content_segments FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
DROP TRIGGER fsh_shut_u ON segment_translations;
CREATE TRIGGER fsh_shut_u BEFORE UPDATE ON segment_translations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
DROP TRIGGER fsh_shut_u ON card_citations;
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF quote, locator_json, content_id ON card_citations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
DROP TRIGGER fsh_shut_i ON content_segments;
CREATE FUNCTION fsh_keep() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE old_value text; BEGIN
    EXECUTE format('SELECT ($1).%I', TG_ARGV[0]) INTO old_value USING OLD;
    IF NOT EXISTS (SELECT 1 FROM fsh_names n WHERE n.name = old_value AND n.ok AND n.rules <> '') THEN RAISE EXCEPTION 'TEXT_LOCKED' USING ERRCODE = 'integrity_constraint_violation'; END IF;
    RETURN NEW; END $$;
CREATE TRIGGER fsh_keep_canonical_name BEFORE UPDATE OF canonical_name ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.canonical_name, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('canonical_name');
CREATE TRIGGER fsh_keep_moniker BEFORE UPDATE OF moniker ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.moniker, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('moniker');
CREATE TRIGGER fsh_keep_bio BEFORE UPDATE OF bio ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.bio, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('bio');
CREATE TRIGGER fsh_keep_avatar_url BEFORE UPDATE OF avatar_url ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.avatar_url, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('avatar_url');
CREATE TRIGGER fsh_keep_affiliation BEFORE UPDATE OF affiliation ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.affiliation, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('affiliation');
CREATE TRIGGER fsh_keep_homepage BEFORE UPDATE OF homepage ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.homepage, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('homepage');
CREATE TRIGGER fsh_keep_external_ids BEFORE UPDATE OF external_ids ON persons FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.external_ids, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('external_ids');
CREATE TRIGGER fsh_keep_url BEFORE UPDATE OF url ON sources FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.url, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('url');
CREATE TRIGGER fsh_keep_title BEFORE UPDATE OF title ON sources FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.title, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('title');
CREATE TRIGGER fsh_keep_avatar_url BEFORE UPDATE OF avatar_url ON sources FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.avatar_url, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('avatar_url');
CREATE TRIGGER fsh_keep_notes BEFORE UPDATE OF notes ON sources FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.notes, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('notes');
CREATE TRIGGER fsh_keep_crawl_cursor BEFORE UPDATE OF crawl_cursor ON sources FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.crawl_cursor, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('crawl_cursor');
CREATE TRIGGER fsh_keep_url BEFORE UPDATE OF url ON person_links FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.url, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('url');
CREATE TRIGGER fsh_keep_handle BEFORE UPDATE OF handle ON person_links FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.handle, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('handle');
CREATE TRIGGER fsh_keep_label BEFORE UPDATE OF label ON person_links FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.label, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('label');
CREATE TRIGGER fsh_keep_evidence BEFORE UPDATE OF evidence ON person_links FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.evidence, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('evidence');
CREATE TRIGGER fsh_keep_subject BEFORE UPDATE OF subject ON mentions FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.subject, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('subject');
CREATE TRIGGER fsh_keep_said_json BEFORE UPDATE OF said_json ON mentions FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.said_json, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('said_json');
CREATE TRIGGER fsh_keep_proof BEFORE UPDATE OF proof ON mentions FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.proof, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('proof');
CREATE TRIGGER fsh_keep_subject BEFORE UPDATE OF subject ON person_reviews FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.subject, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('subject');
CREATE TRIGGER fsh_keep_source BEFORE UPDATE OF source ON person_reviews FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.source, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('source');
CREATE TRIGGER fsh_keep_said_json BEFORE UPDATE OF said_json ON person_reviews FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on' AND COALESCE(OLD.said_json, '') NOT IN ('', '{}')) EXECUTE FUNCTION fsh_keep('said_json');
CREATE OR REPLACE FUNCTION fsh_shut_vector() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE one embeddings := CASE TG_OP WHEN 'INSERT' THEN NEW ELSE OLD END; BEGIN
    IF one.kind <> 'card' THEN RETURN NULL; END IF;
    RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END; END $$;
