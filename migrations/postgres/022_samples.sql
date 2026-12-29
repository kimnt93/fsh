-- 022: samples of the cards, what stops a version, what takes its cards back, and sources that bring nothing (FSH-16). The same as `migrations/022_samples.sql`, which
-- says what each table is for, in the words of PostgreSQL.

CREATE TABLE samples (
    id bigint PRIMARY KEY,
    skill text COLLATE "C" NOT NULL CHECK (skill IN ('fsh-cards','fsh-people')),
    version text COLLATE "C",
    why text COLLATE "C" NOT NULL CHECK (why IN ('cards','days','week')),
    among bigint NOT NULL,
    upto bigint NOT NULL,
    run_id bigint REFERENCES agent_runs(id) ON DELETE SET NULL DEFERRABLE,
    drawn_at text COLLATE "C" NOT NULL
);
INSERT INTO fsh_numbers (tab, last) VALUES ('samples', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON samples FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE INDEX idx_samples_skill ON samples (skill, id);

CREATE TABLE sample_cards (
    number bigint PRIMARY KEY,
    sample_id bigint NOT NULL REFERENCES samples(id) DEFERRABLE,
    decision_id bigint NOT NULL UNIQUE REFERENCES dedup_decisions(id) DEFERRABLE,
    for_owner bigint NOT NULL DEFAULT 0 CHECK (for_owner IN (0,1))
);
CREATE INDEX idx_sample_cards_sample ON sample_cards (sample_id);

CREATE TABLE sample_answers (
    id bigint PRIMARY KEY,
    number bigint NOT NULL REFERENCES sample_cards(number) ON DELETE CASCADE DEFERRABLE,
    by text COLLATE "C" NOT NULL CHECK (by IN ('agent','owner')),
    answer text COLLATE "C" NOT NULL CHECK (answer IN ('right','unclear','wrong')),
    cause text COLLATE "C" CHECK (cause IN ('quote','condition','person','worthless')),
    seconds bigint CHECK (seconds BETWEEN 0 AND 300),
    skill_version text COLLATE "C",
    run_id bigint REFERENCES agent_runs(id) ON DELETE SET NULL DEFERRABLE,
    created_at text COLLATE "C" NOT NULL,
    CHECK ((answer = 'wrong') = (cause IS NOT NULL))
);
INSERT INTO fsh_numbers (tab, last) VALUES ('sample_answers', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON sample_answers FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE INDEX idx_sample_answers_number ON sample_answers (number, by, id);

CREATE TABLE sample_questions (
    decision_id bigint PRIMARY KEY REFERENCES person_decisions(id) ON DELETE CASCADE DEFERRABLE,
    sample_id bigint NOT NULL REFERENCES samples(id) DEFERRABLE
);
CREATE INDEX idx_sample_questions_sample ON sample_questions (sample_id);

CREATE TABLE judged_from (
    skill text COLLATE "C" NOT NULL,
    version text COLLATE "C" NOT NULL,
    after bigint NOT NULL,
    at text COLLATE "C" NOT NULL,
    PRIMARY KEY (skill, version)
);

CREATE TABLE take_backs (
    id bigint PRIMARY KEY,
    skill text COLLATE "C" NOT NULL CHECK (skill IN ('fsh-cards','fsh-read')),
    site text COLLATE "C",
    version text COLLATE "C" NOT NULL,
    quotes bigint NOT NULL DEFAULT 0,
    cards bigint NOT NULL DEFAULT 0,
    at text COLLATE "C" NOT NULL,
    undone_at text COLLATE "C",
    CHECK ((skill = 'fsh-read') = (site IS NOT NULL))
);
INSERT INTO fsh_numbers (tab, last) VALUES ('take_backs', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON take_backs FOR EACH ROW EXECUTE FUNCTION fsh_number();

CREATE TABLE take_back_rows (
    take_back_id bigint NOT NULL REFERENCES take_backs(id) DEFERRABLE,
    tab text COLLATE "C" NOT NULL CHECK (tab IN ('card_citations','knowledge_cards')),
    key bigint NOT NULL,
    state bigint,
    before text COLLATE "C",
    after text COLLATE "C" NOT NULL,
    PRIMARY KEY (take_back_id, tab, key)
);

CREATE TABLE worked_texts (
    id bigint PRIMARY KEY,
    content_id text COLLATE "C" NOT NULL REFERENCES contents(id) ON DELETE CASCADE DEFERRABLE,
    source_id text COLLATE "C" REFERENCES sources(id) ON DELETE CASCADE DEFERRABLE,
    site text COLLATE "C",
    author text COLLATE "C",
    new_card bigint NOT NULL CHECK (new_card IN (0,1)),
    run_id bigint REFERENCES agent_runs(id) ON DELETE SET NULL DEFERRABLE,
    at text COLLATE "C" NOT NULL,
    CHECK ((site IS NULL) = (author IS NULL) AND (site IS NULL) <> (source_id IS NULL))
);
INSERT INTO fsh_numbers (tab, last) VALUES ('worked_texts', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON worked_texts FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE INDEX idx_worked_texts_content ON worked_texts (content_id);
CREATE INDEX idx_worked_texts_source ON worked_texts (source_id, id) WHERE source_id IS NOT NULL;
CREATE INDEX idx_worked_texts_author ON worked_texts (site, author, id) WHERE site IS NOT NULL;

CREATE TABLE source_pauses (
    id bigint PRIMARY KEY,
    source_id text COLLATE "C" REFERENCES sources(id) ON DELETE CASCADE DEFERRABLE,
    site text COLLATE "C",
    author text COLLATE "C",
    texts bigint NOT NULL,
    paused_at text COLLATE "C" NOT NULL,
    resumed_at text COLLATE "C",
    resumed_by text COLLATE "C" CHECK (resumed_by IN ('agent','owner')),
    resumed_after bigint,
    CHECK ((site IS NULL) = (author IS NULL) AND (site IS NULL) <> (source_id IS NULL)),
    CHECK ((resumed_at IS NULL) = (resumed_by IS NULL) AND (resumed_at IS NULL) = (resumed_after IS NULL))
);
INSERT INTO fsh_numbers (tab, last) VALUES ('source_pauses', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON source_pauses FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE UNIQUE INDEX one_pause_of_a_source ON source_pauses (source_id) WHERE resumed_at IS NULL AND source_id IS NOT NULL;
CREATE UNIQUE INDEX one_pause_of_an_author ON source_pauses (site, author) WHERE resumed_at IS NULL AND site IS NOT NULL;

CREATE TABLE learn_tries (
    id bigint PRIMARY KEY,
    site text COLLATE "C" NOT NULL,
    begun_at text COLLATE "C" NOT NULL,
    run_id bigint REFERENCES agent_runs(id) ON DELETE SET NULL DEFERRABLE
);
INSERT INTO fsh_numbers (tab, last) VALUES ('learn_tries', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON learn_tries FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE INDEX idx_learn_tries_site ON learn_tries (site, id);
CREATE INDEX idx_dedup_version ON dedup_decisions (transformer_version, decision, id);
CREATE INDEX idx_citations_version ON card_citations (skill_version, card_id);

-- --- the name of an author on a site is a word from outside (`020_six_skills.sql`)

CREATE FUNCTION fsh_names_worked_texts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.author]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF author ON worked_texts FOR EACH ROW EXECUTE FUNCTION fsh_names_worked_texts();
CREATE FUNCTION fsh_names_source_pauses() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY[NEW.author]);
    RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF author ON source_pauses FOR EACH ROW EXECUTE FUNCTION fsh_names_source_pauses();

-- --- what is said of each new column (`019_start.sql`): how SQLite has it, and that the server keeps no sample of a text

DO $$ DECLARE it record; BEGIN
    FOR it IN SELECT * FROM (VALUES ('samples', 'id', 'INTEGER 1'), ('samples', 'skill', 'TEXT!'), ('samples', 'version', 'TEXT'), ('samples', 'why', 'TEXT!'), ('samples', 'among', 'INTEGER!'), ('samples', 'upto', 'INTEGER!'),
        ('samples', 'run_id', 'INTEGER'), ('samples', 'drawn_at', 'TEXT!'),
        ('sample_cards', 'number', 'INTEGER 1'), ('sample_cards', 'sample_id', 'INTEGER!'), ('sample_cards', 'decision_id', 'INTEGER!'), ('sample_cards', 'for_owner', 'INTEGER!'),
        ('sample_answers', 'id', 'INTEGER 1'), ('sample_answers', 'number', 'INTEGER!'), ('sample_answers', 'by', 'TEXT!'), ('sample_answers', 'answer', 'TEXT!'),
        ('sample_answers', 'cause', 'TEXT'), ('sample_answers', 'seconds', 'INTEGER'), ('sample_answers', 'skill_version', 'TEXT'), ('sample_answers', 'run_id', 'INTEGER'),
        ('sample_answers', 'created_at', 'TEXT!'),
        ('sample_questions', 'decision_id', 'INTEGER 1'), ('sample_questions', 'sample_id', 'INTEGER!'),
        ('judged_from', 'skill', 'TEXT! 1'), ('judged_from', 'version', 'TEXT! 2'), ('judged_from', 'after', 'INTEGER!'), ('judged_from', 'at', 'TEXT!'),
        ('take_backs', 'id', 'INTEGER 1'), ('take_backs', 'skill', 'TEXT!'), ('take_backs', 'site', 'TEXT'), ('take_backs', 'version', 'TEXT!'),
        ('take_backs', 'quotes', 'INTEGER!'), ('take_backs', 'cards', 'INTEGER!'), ('take_backs', 'at', 'TEXT!'), ('take_backs', 'undone_at', 'TEXT'),
        ('take_back_rows', 'take_back_id', 'INTEGER! 1'), ('take_back_rows', 'tab', 'TEXT! 2'), ('take_back_rows', 'key', 'INTEGER! 3'), ('take_back_rows', 'state', 'INTEGER'),
        ('take_back_rows', 'before', 'TEXT'), ('take_back_rows', 'after', 'TEXT!'),
        ('worked_texts', 'id', 'INTEGER 1'), ('worked_texts', 'content_id', 'TEXT!'), ('worked_texts', 'source_id', 'TEXT'), ('worked_texts', 'site', 'TEXT'),
        ('worked_texts', 'author', 'TEXT'), ('worked_texts', 'new_card', 'INTEGER!'), ('worked_texts', 'run_id', 'INTEGER'), ('worked_texts', 'at', 'TEXT!'),
        ('source_pauses', 'id', 'INTEGER 1'), ('source_pauses', 'source_id', 'TEXT'), ('source_pauses', 'site', 'TEXT'), ('source_pauses', 'author', 'TEXT'),
        ('source_pauses', 'texts', 'INTEGER!'), ('source_pauses', 'paused_at', 'TEXT!'), ('source_pauses', 'resumed_at', 'TEXT'), ('source_pauses', 'resumed_by', 'TEXT'),
        ('source_pauses', 'resumed_after', 'INTEGER'),
        ('learn_tries', 'id', 'INTEGER 1'), ('learn_tries', 'site', 'TEXT!'), ('learn_tries', 'begun_at', 'TEXT!'), ('learn_tries', 'run_id', 'INTEGER')) x(tab, col, said) LOOP
        EXECUTE format('COMMENT ON COLUMN %I.%I IS %L', it.tab, it.col, it.said);
        IF it.said LIKE 'TEXT%' AND (it.tab = 'judged_from' OR it.col NOT IN ('skill', 'why', 'by', 'answer', 'cause', 'tab', 'resumed_by')) THEN EXECUTE format('ALTER TABLE %I ALTER COLUMN %I SET STATISTICS 0', it.tab, it.col); END IF;
    END LOOP; END $$;
