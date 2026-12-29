-- 021: the mistakes that the gate of a changed skill lets both versions repeat (FSH-15, contract C20). The same as `migrations/021_the_gate.sql`, in the words of
-- PostgreSQL.

CREATE TABLE mistakes (
    id bigint PRIMARY KEY,
    skill text COLLATE "C" NOT NULL CHECK (skill IN ('fsh-cards','fsh-people')),
    number bigint NOT NULL,
    version text COLLATE "C" NOT NULL,
    old_version text COLLATE "C" NOT NULL,
    cause text COLLATE "C" NOT NULL,
    token text COLLATE "C" NOT NULL UNIQUE,
    given_json text COLLATE "C" NOT NULL CHECK (given_json IS JSON),
    key_json text COLLATE "C" NOT NULL CHECK (key_json IS JSON),
    program text COLLATE "C" NOT NULL,
    model text COLLATE "C" NOT NULL,
    run_id bigint REFERENCES agent_runs(id) ON DELETE SET NULL DEFERRABLE,
    old_runs bigint NOT NULL DEFAULT 0,
    old_solved bigint NOT NULL DEFAULT 0,
    new_runs bigint NOT NULL DEFAULT 0,
    new_solved bigint NOT NULL DEFAULT 0,
    added_at text COLLATE "C" NOT NULL,
    UNIQUE (skill, number, version)
);
INSERT INTO fsh_numbers (tab, last) VALUES ('mistakes', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON mistakes FOR EACH ROW EXECUTE FUNCTION fsh_number();

-- --- what is said of each new column (`019_start.sql`): how SQLite has it, and that the server keeps no sample of a text

DO $$ DECLARE it record; BEGIN
    FOR it IN SELECT * FROM (VALUES ('mistakes', 'id', 'INTEGER 1'), ('mistakes', 'skill', 'TEXT!'), ('mistakes', 'number', 'INTEGER!'), ('mistakes', 'version', 'TEXT!'), ('mistakes',
                                  'old_version', 'TEXT!'), ('mistakes', 'cause', 'TEXT!'), ('mistakes', 'token', 'TEXT!'), ('mistakes', 'given_json',
                                  'TEXT!'), ('mistakes', 'key_json', 'TEXT!'), ('mistakes', 'program', 'TEXT!'), ('mistakes', 'model', 'TEXT!'),
                                  ('mistakes', 'run_id', 'INTEGER'), ('mistakes', 'old_runs', 'INTEGER!'), ('mistakes', 'old_solved', 'INTEGER!'),
                                  ('mistakes', 'new_runs', 'INTEGER!'), ('mistakes', 'new_solved', 'INTEGER!'), ('mistakes', 'added_at', 'TEXT!')) x(tab, col, said) LOOP
        EXECUTE format('COMMENT ON COLUMN %I.%I IS %L', it.tab, it.col, it.said);
        IF it.said LIKE 'TEXT%' AND it.col <> 'skill' THEN EXECUTE format('ALTER TABLE %I ALTER COLUMN %I SET STATISTICS 0', it.tab, it.col); END IF;
    END LOOP; END $$;
