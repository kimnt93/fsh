-- The store of fsh on PostgreSQL as migration 019 leaves it on SQLite: the same tables, columns and rules (specs/01-database.md).
-- Everything stands in the schema `fsh`. Text sorts by its bytes, times are text, and a truth is 0 or 1, as on SQLite.

CREATE SCHEMA IF NOT EXISTS fsh;

-- --- what SQLite has and PostgreSQL has not, or does differently ------------------------------------------------------------
-- `fsh/core/wording.py` changes the words of a statement; the functions that it calls and those that keep their name stand here.

-- `value` is there so that this is not worked out before the case that needs it.
CREATE FUNCTION fsh.refuse(what text, value text) RETURNS text LANGUAGE plpgsql IMMUTABLE AS $$ BEGIN RAISE EXCEPTION '%: %', what, value; END $$;

-- The time of a statement, in UTC.
CREATE FUNCTION fsh.now() RETURNS text STABLE LANGUAGE sql RETURN to_char(statement_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') COLLATE "C";
CREATE FUNCTION fsh.stamp() RETURNS text STABLE LANGUAGE sql RETURN to_char(statement_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') COLLATE "C";
CREATE FUNCTION fsh.today() RETURNS text STABLE LANGUAGE sql RETURN to_char(statement_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD') COLLATE "C";

-- The text of a time as SQLite reads it, else NULL. A day that the month does not have counts on into the next one.
CREATE FUNCTION fsh.moment(said text) RETURNS timestamp STABLE LANGUAGE sql RETURN (
    SELECT CASE WHEN said = 'now' THEN date_trunc('milliseconds', statement_timestamp() AT TIME ZONE 'UTC')
                WHEN m[2]::int BETWEEN 1 AND 12 AND m[3]::int BETWEEN 1 AND 31 AND COALESCE(m[4]::int, 0) <= 24 AND COALESCE(m[5]::int, 0) <= 59 AND COALESCE(m[6]::float8, 0) < 60 AND m[1]::int > 0
                 AND COALESCE(m[8]::int, 0) <= 14 AND COALESCE(m[9]::int, 0) <= 59
                THEN make_date(m[1]::int, m[2]::int, 1) + make_interval(days => m[3]::int - 1, hours => COALESCE(m[4]::int, 0), mins => COALESCE(m[5]::int, 0), secs => COALESCE(m[6]::float8, 0))
                     - CASE m[7] WHEN '-' THEN -1 ELSE 1 END * make_interval(hours => COALESCE(m[8]::int, 0), mins => COALESCE(m[9]::int, 0)) END
    FROM (SELECT regexp_match(said, '^(\d{4})-(\d\d)-(\d\d)(?:[T ][ \t\n\r\f\v]*(\d\d):(\d\d)(?::(\d\d(?:\.\d+)?))?[ \t\n\r\f\v]*(?:[zZ]|([+-])(\d\d):(\d\d))?[ \t\n\r\f\v]*|[ \t\n\r\f\v]*)$')) AS read(m));
CREATE FUNCTION fsh.date(said text, VARIADIC then_by text[] DEFAULT '{}') RETURNS text STABLE LANGUAGE sql RETURN (
    WITH RECURSIVE step(n, at) AS (SELECT 0, fsh.moment(said) UNION ALL SELECT n + 1, at + then_by[n + 1]::interval FROM step WHERE n < cardinality(then_by))
    SELECT CASE WHEN at < '10000-01-01' THEN to_char(at, 'YYYY-MM-DD') COLLATE "C" END FROM step ORDER BY n DESC LIMIT 1);
CREATE FUNCTION fsh.datetime(said text) RETURNS text STABLE LANGUAGE sql RETURN
    CASE WHEN fsh.moment(said) < '10000-01-01' THEN to_char(fsh.moment(said), 'YYYY-MM-DD HH24:MI:SS') COLLATE "C" END;
CREATE FUNCTION fsh.unixepoch(said text) RETURNS bigint STABLE LANGUAGE sql RETURN floor(extract(epoch FROM fsh.moment(said)))::bigint;
CREATE FUNCTION fsh.julianday(said text) RETURNS double precision STABLE LANGUAGE sql RETURN extract(epoch FROM fsh.moment(said))::float8 / 86400 + 2440587.5;
CREATE FUNCTION fsh.strftime(form text, said text) RETURNS text STABLE LANGUAGE sql RETURN
    CASE form WHEN '%Y-%m-%dT%H:%M:%SZ' THEN to_char(fsh.moment(said), 'YYYY-MM-DD"T"HH24:MI:SS"Z"') COLLATE "C" ELSE fsh.refuse('strftime of fsh knows one form only', form) END;
CREATE FUNCTION fsh.strftime(form text, seconds bigint, unit text) RETURNS text STABLE LANGUAGE sql RETURN
    CASE WHEN unit = 'unixepoch' THEN fsh.strftime(form, to_char(to_timestamp(seconds) AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')) ELSE fsh.refuse('strftime of fsh knows one form only', form) END;

-- Numbers. A text that is no number is 0, and `12 days` is 12.
CREATE FUNCTION fsh.whole(said text) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN
    (SELECT LEAST(GREATEST(COALESCE(n, 0), -9223372036854775808), 9223372036854775807)::bigint FROM (SELECT CASE WHEN said IS NOT NULL THEN substring(said FROM '^[ \t\n\r\f\v]*([+-]?\d+)')::numeric END, said IS NULL) AS x(n, empty) WHERE NOT empty);
CREATE FUNCTION fsh.whole(said double precision) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN said >= 9223372036854775807::float8 THEN 9223372036854775807 WHEN said <= -9223372036854775808::float8 THEN -9223372036854775808 ELSE trunc(said)::bigint END;
CREATE FUNCTION fsh.whole(said bigint) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN said;
CREATE FUNCTION fsh.whole(said boolean) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN said::int::bigint;
CREATE FUNCTION fsh.most(rows bigint) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN rows >= 0 THEN rows END;  -- a limit below 0 is none
CREATE FUNCTION fsh.random() RETURNS bigint VOLATILE LANGUAGE sql RETURN ('x' || substr(replace(gen_random_uuid()::text, '-', ''), 17, 1) || substr(replace(gen_random_uuid()::text, '-', ''), 18, 15))::bit(64)::bigint;
-- Of two values, NULL when one is.
CREATE FUNCTION fsh.max(a text, b text) RETURNS text IMMUTABLE LANGUAGE sql RETURN CASE WHEN a IS NOT NULL AND b IS NOT NULL THEN GREATEST(a COLLATE "C", b COLLATE "C") END;
CREATE FUNCTION fsh.min(a text, b text) RETURNS text IMMUTABLE LANGUAGE sql RETURN CASE WHEN a IS NOT NULL AND b IS NOT NULL THEN LEAST(a COLLATE "C", b COLLATE "C") END;
CREATE FUNCTION fsh.max(a bigint, b bigint) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN a IS NOT NULL AND b IS NOT NULL THEN GREATEST(a, b) END;
CREATE FUNCTION fsh.min(a bigint, b bigint) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN a IS NOT NULL AND b IS NOT NULL THEN LEAST(a, b) END;
CREATE FUNCTION fsh.iif(yes boolean, a text, b text) RETURNS text IMMUTABLE LANGUAGE sql RETURN CASE WHEN yes THEN a ELSE b END;
CREATE FUNCTION fsh.iif(yes boolean, a bigint, b bigint) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN yes THEN a ELSE b END;
-- How many are true, and whether one is: SQLite counts a truth as 1.
CREATE FUNCTION fsh.count_true(n bigint, one boolean) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN one IS NULL THEN n ELSE COALESCE(n, 0) + one::int END;
CREATE FUNCTION fsh.any_true(n bigint, one boolean) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN one IS NULL THEN n ELSE GREATEST(COALESCE(n, 0), one::int) END;
CREATE FUNCTION fsh.all_true(n bigint, one boolean) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN CASE WHEN one IS NULL THEN n ELSE LEAST(COALESCE(n, 1), one::int) END;
CREATE AGGREGATE fsh.sum(boolean) (SFUNC = fsh.count_true, STYPE = bigint);
CREATE AGGREGATE fsh.max(boolean) (SFUNC = fsh.any_true, STYPE = bigint);
CREATE AGGREGATE fsh.min(boolean) (SFUNC = fsh.all_true, STYPE = bigint);

CREATE FUNCTION fsh.round(said double precision) RETURNS double precision IMMUTABLE LANGUAGE sql RETURN CASE WHEN said < 0 THEN -floor(-said + 0.5) ELSE floor(said + 0.5) END;
CREATE FUNCTION fsh.round(said double precision, places bigint) RETURNS double precision IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN abs(said) < 1e15 THEN fsh.round(said * power(10::float8, LEAST(GREATEST(places, 0), 15))) / power(10::float8, LEAST(GREATEST(places, 0), 15)) ELSE said END;
CREATE FUNCTION fsh.ifnull(a text, b text) RETURNS text IMMUTABLE LANGUAGE sql RETURN COALESCE(a, b);
CREATE FUNCTION fsh.ifnull(a bigint, b bigint) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN COALESCE(a, b);
CREATE FUNCTION fsh.joined(so_far text, said text, sign text) RETURNS text IMMUTABLE LANGUAGE sql RETURN CASE WHEN said IS NULL THEN so_far WHEN so_far IS NULL THEN said ELSE so_far || COALESCE(sign, '') || said END;
CREATE FUNCTION fsh.joined(so_far text, said text) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.joined(so_far, said, ',');
CREATE FUNCTION fsh.joined(so_far text, said bigint) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.joined(so_far, said::text, ',');
CREATE FUNCTION fsh.joined(so_far text, said bigint, sign text) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.joined(so_far, said::text, sign);
CREATE AGGREGATE fsh.group_concat(text) (SFUNC = fsh.joined, STYPE = text);
CREATE AGGREGATE fsh.group_concat(text, text) (SFUNC = fsh.joined, STYPE = text);
CREATE AGGREGATE fsh.group_concat(bigint) (SFUNC = fsh.joined, STYPE = text);
CREATE AGGREGATE fsh.group_concat(bigint, text) (SFUNC = fsh.joined, STYPE = text);

-- Text. Only the letters of ASCII have a small and a capital form, and a sign is a code point.
CREATE FUNCTION fsh.lower(said text) RETURNS text IMMUTABLE LANGUAGE sql RETURN pg_catalog.lower(said COLLATE "C");
CREATE FUNCTION fsh.upper(said text) RETURNS text IMMUTABLE LANGUAGE sql RETURN pg_catalog.upper(said COLLATE "C");
CREATE FUNCTION fsh.hex(said bytea) RETURNS text IMMUTABLE LANGUAGE sql RETURN COALESCE(pg_catalog.upper(encode(said, 'hex')), '') COLLATE "C";
CREATE FUNCTION fsh.hex(said text) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.hex(convert_to(said, 'UTF8'));
CREATE FUNCTION fsh.hex(said bigint) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.hex(said::text);
CREATE FUNCTION fsh.instr(said text, part text) RETURNS bigint IMMUTABLE LANGUAGE sql RETURN strpos(said COLLATE "C", part COLLATE "C")::bigint;
CREATE FUNCTION fsh.substr(said text, start bigint, much bigint) RETURNS text IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN much >= 0 THEN pg_catalog.substr(said, start::int, LEAST(much, 1000000000)::int) WHEN start + much > 0 THEN fsh.refuse('substr of fsh does not count backwards', much::text) ELSE pg_catalog.left(said, GREATEST(start - 1, 0)::int) END;
CREATE FUNCTION fsh.bytes(said text) RETURNS bytea IMMUTABLE LANGUAGE sql RETURN convert_to(said, 'UTF8');
CREATE FUNCTION fsh.globbed(said text, pattern text) RETURNS boolean IMMUTABLE LANGUAGE sql RETURN
    (said COLLATE "C") ~ ('^(?:' || (SELECT COALESCE(string_agg(CASE WHEN p[1] = '*' THEN '.*' WHEN p[1] = '?' THEN '.' WHEN length(p[1]) > 1 THEN replace(p[1], '\', '\\') WHEN p[1] ~ '[a-zA-Z0-9_ ]' OR ascii(p[1]) > 127 THEN p[1] ELSE '\' || p[1] END, '' ORDER BY n), '')
                                      FROM regexp_matches(pattern, '(\[\^?\]?[^]]*\]|.)', 'gs') WITH ORDINALITY AS part(p, n)) || ')$');
CREATE FUNCTION fsh.not_globbed(said text, pattern text) RETURNS boolean IMMUTABLE LANGUAGE sql RETURN NOT fsh.globbed(said, pattern);
CREATE OPERATOR fsh.@~ (LEFTARG = text, RIGHTARG = text, FUNCTION = fsh.globbed);
CREATE OPERATOR fsh.!@~ (LEFTARG = text, RIGHTARG = text, FUNCTION = fsh.not_globbed);

-- JSON, in the order in which it was written. PostgreSQL has no text with a zero byte: written as `\u0000` in JSON, it is read as U+FFFD.
CREATE FUNCTION fsh.json(said text) RETURNS json IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN strpos(said, '\u0000') > 0 THEN regexp_replace(said, '(?<!\\)((?:\\\\)*)\\u0000', '\1\ufffd', 'g')::json ELSE said::json END;
CREATE TYPE fsh.element AS (key text COLLATE "C", value text COLLATE "C");
CREATE FUNCTION fsh.plain(j json) RETURNS text IMMUTABLE LANGUAGE sql RETURN
    CASE json_typeof(j) WHEN 'null' THEN NULL WHEN 'boolean' THEN CASE j::text WHEN 'true' THEN '1' ELSE '0' END WHEN 'string' THEN j #>> '{}' ELSE j::text END COLLATE "C";
CREATE FUNCTION fsh.way(path text) RETURNS text[] IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN path = '$' THEN '{}'::text[] WHEN path ~ '^\$(\.[A-Za-z_]\w*)+$' THEN string_to_array(pg_catalog.substr(path, 3), '.') ELSE ARRAY[fsh.refuse('a path of fsh names fields alone', path)] END;
CREATE FUNCTION fsh.json_each(said text) RETURNS SETOF fsh.element IMMUTABLE LANGUAGE sql AS $$
    SELECT (n - 1)::text, fsh.plain(j) FROM pg_catalog.json_array_elements(CASE WHEN pg_catalog.json_typeof(fsh.json(said)) = 'array' THEN fsh.json(said) END) WITH ORDINALITY AS a(j, n)
    UNION ALL SELECT o.key, fsh.plain(o.value) FROM pg_catalog.json_each(CASE WHEN pg_catalog.json_typeof(fsh.json(said)) = 'object' THEN fsh.json(said) END) o
    UNION ALL SELECT NULL, fsh.plain(fsh.json(said)) WHERE pg_catalog.json_typeof(fsh.json(said)) NOT IN ('array', 'object') $$;
CREATE FUNCTION fsh.json_extract(said text, path text) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.plain(fsh.json(said) #> fsh.way(path));
CREATE FUNCTION fsh.json_inside(said text, path text) RETURNS json IMMUTABLE LANGUAGE sql RETURN  -- inside a list or an object that is made: a list stays one
    (SELECT CASE WHEN json_typeof(j) = 'boolean' THEN fsh.plain(j)::json ELSE j END FROM (SELECT fsh.json(said) #> fsh.way(path)) AS x(j));
CREATE FUNCTION fsh.json_array_length(said text, path text DEFAULT '$') RETURNS bigint IMMUTABLE LANGUAGE sql RETURN
    (SELECT CASE WHEN json_typeof(j) = 'array' THEN pg_catalog.json_array_length(j) WHEN j IS NOT NULL THEN 0 END::bigint FROM (SELECT fsh.json(said) #> fsh.way(path)) AS x(j));
CREATE FUNCTION fsh.changed(said json, way text[], put json) RETURNS json IMMUTABLE LANGUAGE plpgsql AS $$  -- `put`: NULL takes the field out
DECLARE there boolean := said ->> way[1] IS NOT NULL OR (said -> way[1]) IS NOT NULL;
BEGIN
    IF cardinality(way) = 0 THEN RETURN put; END IF;
    RETURN (SELECT '{' || COALESCE(string_agg(piece, ',' ORDER BY n), '') || '}' FROM (
        SELECT n, to_json(key)::text || ':' || (CASE WHEN key = way[1] THEN CASE WHEN cardinality(way) = 1 THEN put WHEN json_typeof(value) = 'object' THEN fsh.changed(value, way[2:], put) ELSE value END ELSE value END)::text
        FROM pg_catalog.json_each(said) WITH ORDINALITY AS o(key, value, n)
        UNION ALL SELECT 1000000000, to_json(way[1])::text || ':' || CASE WHEN cardinality(way) = 1 THEN put ELSE fsh.changed('{}', way[2:], put) END::text WHERE NOT there) AS x(n, piece) WHERE piece IS NOT NULL);
END $$;
CREATE FUNCTION fsh.json_set(said text, path text, put text, path2 text, put2 text) RETURNS text IMMUTABLE LANGUAGE sql RETURN
    fsh.changed(fsh.changed(fsh.json(said), fsh.way(path), COALESCE(to_json(put), 'null')), fsh.way(path2), COALESCE(to_json(put2), 'null'))::text COLLATE "C";
-- A list and an object as SQLite writes them: without a space.
CREATE FUNCTION fsh.packed(j json) RETURNS text IMMUTABLE LANGUAGE sql RETURN
    CASE json_typeof(j) WHEN 'array' THEN (SELECT '[' || COALESCE(string_agg(e::text, ',' ORDER BY n), '') || ']' FROM pg_catalog.json_array_elements(j) WITH ORDINALITY AS a(e, n))
                        ELSE (SELECT '{' || COALESCE(string_agg(to_json(key)::text || ':' || value::text, ',' ORDER BY n), '') || '}' FROM pg_catalog.json_each(j) WITH ORDINALITY AS o(key, value, n)) END COLLATE "C";
CREATE FUNCTION fsh.json_remove(said text, path text) RETURNS text IMMUTABLE LANGUAGE sql RETURN fsh.changed(fsh.json(said), fsh.way(path), NULL)::text COLLATE "C";

-- A row of its own for one address, name or id. An entry of an index has room for 2.7 kB, and an address can be longer: such a one stands there with its hash.
CREATE FUNCTION fsh.entry(said text) RETURNS text IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN octet_length(said) <= 1000 THEN said ELSE pg_catalog.left(said, 200) || ' ' || encode(sha256(convert_to(said, 'UTF8')), 'hex') END COLLATE "C";

-- --- the word index ---------------------------------------------------------------------------------------------------------
-- A row holds its words in their order, each behind a letter for its column (`fsh/core/words.py`). NULL: they are not made yet; a transaction makes them before it ends.

-- How often the words `row` stand there one after the other; `open`: the last one is only the beginning of a word.
CREATE FUNCTION fsh.times(words text[], wanted text[], open bigint) RETURNS bigint IMMUTABLE LANGUAGE sql AS $$
    SELECT CASE WHEN cardinality(wanted) = 1 AND open = 0 THEN cardinality(array_positions(words, wanted[1]))::bigint ELSE
        (SELECT COUNT(*) FROM generate_subscripts(words, 1) i WHERE (open = 1 OR words[i] = wanted[1]) AND words[i:i + cardinality(wanted) - 1 - open::int] = wanted[1:cardinality(wanted) - open::int]
            AND (open = 0 OR starts_with(words[i + cardinality(wanted) - 1], wanted[cardinality(wanted)]))) END $$;
CREATE FUNCTION fsh.weight(hits bigint, total bigint) RETURNS double precision IMMUTABLE LANGUAGE sql RETURN
    CASE WHEN ln((total - hits + 0.5::float8) / (hits + 0.5::float8)) <= 0 THEN 1e-6::float8 ELSE ln((total - hits + 0.5::float8) / (hits + 0.5::float8)) END;
CREATE FUNCTION fsh.often(times double precision, size bigint, middle double precision) RETURNS double precision IMMUTABLE LANGUAGE sql RETURN
    times * 2.2::float8 / (times + 1.2::float8 * (1 - 0.75::float8 + 0.75::float8 * size / middle));

-- --- the tables --------------------------------------------------------------------------------------------------------------

CREATE TABLE schema_migrations (
    version bigint PRIMARY KEY,
    name text COLLATE "C" NOT NULL,
    applied_at text COLLATE "C" DEFAULT fsh.stamp()
);
CREATE TABLE legacy_users (
    id text COLLATE "C" PRIMARY KEY,
    name text COLLATE "C" NOT NULL,
    handle text COLLATE "C",
    platform text COLLATE "C" NOT NULL DEFAULT 'youtube',
    profile_url text COLLATE "C",
    topics text COLLATE "C",
    created_at text COLLATE "C" DEFAULT fsh.stamp(),
    updated_at text COLLATE "C" DEFAULT fsh.stamp()
);
CREATE TABLE legacy_contents (
    id text COLLATE "C" PRIMARY KEY,
    user_id text COLLATE "C" NOT NULL,
    platform text COLLATE "C" NOT NULL DEFAULT 'youtube',
    title text COLLATE "C" NOT NULL,
    url text COLLATE "C" NOT NULL,
    content_type text COLLATE "C" DEFAULT 'video',
    duration bigint DEFAULT 0,
    published_date text COLLATE "C",
    view_count bigint DEFAULT 0,
    description text COLLATE "C",
    transcript_path text COLLATE "C",
    raw_text text COLLATE "C",
    summary text COLLATE "C",
    created_at text COLLATE "C" DEFAULT fsh.stamp()
);
CREATE TABLE legacy_hypotheses (
    id bigint PRIMARY KEY,
    content_id text COLLATE "C" NOT NULL,
    user_id text COLLATE "C" NOT NULL,
    title text COLLATE "C" NOT NULL,
    category text COLLATE "C" NOT NULL,
    direction text COLLATE "C" NOT NULL,
    instrument text COLLATE "C" DEFAULT 'equities',
    hypothesis_statement text COLLATE "C" NOT NULL,
    setup_conditions text COLLATE "C",
    holding_period text COLLATE "C",
    statistical_claim text COLLATE "C",
    invalidation_risk text COLLATE "C",
    timestamp_start double precision DEFAULT 0.0,
    timestamp_end double precision DEFAULT 0.0,
    timestamp_formatted text COLLATE "C",
    verbatim_quote text COLLATE "C" NOT NULL,
    created_at text COLLATE "C" DEFAULT fsh.stamp()
);
CREATE TABLE legacy_skills (
    id bigint PRIMARY KEY,
    skill_name text COLLATE "C" UNIQUE NOT NULL,
    user_id text COLLATE "C" NOT NULL,
    platform text COLLATE "C" NOT NULL DEFAULT 'youtube',
    skill_dir text COLLATE "C" NOT NULL,
    description text COLLATE "C",
    hypotheses_count bigint DEFAULT 0,
    created_at text COLLATE "C" DEFAULT fsh.stamp(),
    skill_type text COLLATE "C" DEFAULT 'improved',
    version text COLLATE "C" DEFAULT '1.0.0',
    author text COLLATE "C" DEFAULT 'finsocnet'
);
CREATE TABLE agent_runs (
    id bigint PRIMARY KEY,
    skill text COLLATE "C" NOT NULL,
    goal text COLLATE "C",
    harness text COLLATE "C",
    model text COLLATE "C",
    parent_run_id bigint,
    started_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    finished_at text COLLATE "C",
    outcome text COLLATE "C" CHECK (outcome IN ('success','partial','failed','aborted')),
    stats_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (stats_json IS JSON),
    errors_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (errors_json IS JSON)
);
CREATE TABLE sources (
    id text COLLATE "C" PRIMARY KEY,
    platform text COLLATE "C" NOT NULL,
    kind text COLLATE "C" NOT NULL,
    url text COLLATE "C",
    title text COLLATE "C",
    person_id text COLLATE "C",
    requires_session bigint NOT NULL DEFAULT 0,
    crawl_cursor text COLLATE "C",
    last_crawled_at text COLLATE "C",
    status text COLLATE "C" NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','blocked','gone','needs_review')),
    notes text COLLATE "C",
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    avatar_url text COLLATE "C",
    avatar_path text COLLATE "C",
    avatar_sha256 text COLLATE "C"
);
CREATE TABLE contents (
    id text COLLATE "C" PRIMARY KEY,
    source_id text COLLATE "C",
    platform text COLLATE "C" NOT NULL,
    content_type text COLLATE "C" NOT NULL,
    url text COLLATE "C",
    title text COLLATE "C",
    description text COLLATE "C",
    author_handle text COLLATE "C",
    author_platform_user_id text COLLATE "C",
    person_id text COLLATE "C",
    published_at text COLLATE "C",
    language text COLLATE "C",
    duration_sec bigint,
    metrics_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (metrics_json IS JSON),
    links_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (links_json IS JSON),
    mentions_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (mentions_json IS JSON),
    media_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (media_json IS JSON),
    extra_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (extra_json IS JSON),
    parent_content_id text COLLATE "C",
    raw_path text COLLATE "C",
    fetch_method text COLLATE "C",
    fetched_at text COLLATE "C",
    content_hash text COLLATE "C",
    duplicate_of text COLLATE "C",
    process_status text COLLATE "C" NOT NULL DEFAULT 'new' CHECK (process_status IN ('metadata_only','new','processing','processed','failed','skipped_duplicate','needs_review')),
    processed_upto_seq bigint NOT NULL DEFAULT -1,
    cards_count bigint NOT NULL DEFAULT 0,
    processed_with text COLLATE "C",
    processed_at text COLLATE "C",
    process_error text COLLATE "C",
    summary text COLLATE "C",
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE content_segments (
    id bigint PRIMARY KEY,
    content_id text COLLATE "C" NOT NULL,
    seq bigint NOT NULL,
    kind text COLLATE "C" NOT NULL,
    locator_json text COLLATE "C" NOT NULL CHECK (locator_json IS JSON),
    author_handle text COLLATE "C",
    person_id text COLLATE "C",
    speaker_hint text COLLATE "C",
    text text COLLATE "C" NOT NULL,
    UNIQUE (content_id, seq)
);
CREATE TABLE persons (
    id text COLLATE "C" PRIMARY KEY,
    canonical_name text COLLATE "C" NOT NULL,
    moniker text COLLATE "C",
    bio text COLLATE "C",
    avatar_url text COLLATE "C",
    trading_style text COLLATE "C",
    primary_markets text COLLATE "C",
    verified_records text COLLATE "C",
    visibility text COLLATE "C" NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private_source')),
    status text COLLATE "C" NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged')),
    merged_into text COLLATE "C",
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    avatar_path text COLLATE "C",
    avatar_sha256 text COLLATE "C",
    avatar_mime text COLLATE "C",
    avatar_fetched_at text COLLATE "C",
    profession text COLLATE "C" CHECK (profession IS NULL OR profession IN ('trader','portfolio_manager','investor','executive','founder','economist','academic','researcher','analyst','strategist', 'author','journalist','educator','regulator','central_banker','other')),
    affiliation text COLLATE "C",
    domains text COLLATE "C",
    homepage text COLLATE "C",
    relevance text COLLATE "C",
    external_ids text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (external_ids IS JSON)
);
CREATE TABLE person_aliases (
    alias_key text COLLATE "C" NOT NULL,
    alias text COLLATE "C" NOT NULL,
    platform text COLLATE "C" NOT NULL DEFAULT '',
    person_id text COLLATE "C" NOT NULL,
    rowid bigint NOT NULL UNIQUE
);
CREATE TABLE person_appearances (
    id bigint PRIMARY KEY,
    person_id text COLLATE "C" NOT NULL,
    content_id text COLLATE "C",
    source_id text COLLATE "C",
    role text COLLATE "C" NOT NULL CHECK (role IN ('owner','guest','host','co_host','author','co_author', 'commenter','member','archive','mentioned')),
    match_confidence double precision NOT NULL DEFAULT 1.0,
    match_status text COLLATE "C" NOT NULL DEFAULT 'confirmed' CHECK (match_status IN ('confirmed','needs_review','rejected')),
    evidence text COLLATE "C",
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    UNIQUE (person_id, content_id, source_id, role)
);
CREATE TABLE vocabulary (
    term text COLLATE "C" PRIMARY KEY CHECK (term ~ '^[a-z0-9][a-z0-9_]*$'),
    label text COLLATE "C" NOT NULL,
    facet text COLLATE "C" NOT NULL CHECK (facet IN ('indicator','pattern','setup','order_type','timeframe','metric', 'concept','instrument','market','event','risk','psychology', 'process','asset_class','data','tool')),
    aliases_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (aliases_json IS JSON),
    broader text COLLATE "C",
    definition text COLLATE "C",
    status text COLLATE "C" NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged')),
    merged_into text COLLATE "C",
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    rowid bigint NOT NULL UNIQUE
);
CREATE TABLE knowledge_cards (
    id bigint PRIMARY KEY,
    card_version bigint NOT NULL,
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('rule','setup','observation','mechanism','definition','metric','practice')),
    domain text COLLATE "C" NOT NULL CHECK (domain IN ('trading_strategy','stock_market','market_microstructure', 'macro_economics','valuation','risk_management','psychology','quant_research', 'derivatives','crypto','forex','fixed_income','general_finance')),
    category text COLLATE "C" NOT NULL CHECK (category IN ('setup_and_screening','entry_and_execution','trade_management', 'risk_and_sizing','psychology_and_review','market_dynamics','concept','research_method')),
    subject text COLLATE "C" NOT NULL,
    claim text COLLATE "C" NOT NULL,
    conditions_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (conditions_json IS JSON),
    action text COLLATE "C" CHECK (action IN ('LONG','SHORT','ADD','EXIT','EXIT_PARTIAL','AVOID','HOLD','SIZE','NONE')),
    horizon text COLLATE "C" CHECK (horizon IN ('intraday','overnight','swing_days','swing_weeks','position','n/a')),
    instruments_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (instruments_json IS JSON),
    regime_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (regime_json IS JSON),
    terms_json text COLLATE "C" NOT NULL CHECK (terms_json IS JSON AND json_array_length(terms_json) >= 1),
    aliases_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (aliases_json IS JSON),
    entities_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (entities_json IS JSON),
    numbers_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (numbers_json IS JSON),
    evidence_level text COLLATE "C" NOT NULL CHECK (evidence_level IN ('anecdotal','claimed','backtested','audited')),
    invalidation text COLLATE "C",
    notes text COLLATE "C",
    status text COLLATE "C" NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged','retired')),
    merged_into bigint,
    transformer_version text COLLATE "C" NOT NULL,
    produced_by text COLLATE "C" NOT NULL,
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE card_links (
    from_card bigint NOT NULL,
    to_card bigint NOT NULL,
    relation text COLLATE "C" NOT NULL CHECK (relation IN ('related','contradicts','prerequisite','example_of','refines')),
    rationale text COLLATE "C",
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    PRIMARY KEY (from_card, to_card, relation),
    CHECK (from_card <> to_card)
);
CREATE TABLE card_history (
    id bigint PRIMARY KEY,
    card_id bigint NOT NULL,
    snapshot_json text COLLATE "C" NOT NULL CHECK (snapshot_json IS JSON),
    reason text COLLATE "C" NOT NULL,
    run_id bigint,
    at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE person_skills (
    id bigint PRIMARY KEY,
    person_id text COLLATE "C" NOT NULL,
    skill_name text COLLATE "C" NOT NULL,
    category text COLLATE "C" NOT NULL CHECK (category IN ('overview','setup_and_screening','entry_and_execution', 'trade_management','risk_and_sizing','psychology_and_review','checklists')),
    title text COLLATE "C" NOT NULL,
    summary text COLLATE "C",
    content_markdown text COLLATE "C" NOT NULL,
    rules_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (rules_json IS JSON),
    source_card_ids_json text COLLATE "C" NOT NULL CHECK (source_card_ids_json IS JSON),
    produced_by text COLLATE "C" NOT NULL,
    run_id bigint,
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    UNIQUE (person_id, skill_name, category)
);
CREATE TABLE explore_queue (
    id bigint PRIMARY KEY,
    target text COLLATE "C" NOT NULL,
    target_kind text COLLATE "C" NOT NULL CHECK (target_kind IN ('url','handle','source','content','query','person','book','paper')),
    platform text COLLATE "C" NOT NULL DEFAULT '',
    action text COLLATE "C" NOT NULL DEFAULT 'fetch' CHECK (action IN ('fetch','list','profile','search','crawl_source')),
    origin text COLLATE "C" NOT NULL CHECK (origin IN ('user','mention','gap','history','citation','person_crosslink', 'search_result','source_refresh','retry')),
    origin_ref text COLLATE "C",
    reason text COLLATE "C",
    priority double precision NOT NULL DEFAULT 0.5 CHECK (priority BETWEEN 0 AND 1),
    status text COLLATE "C" NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','done','failed','deferred','skipped')),
    attempts bigint NOT NULL DEFAULT 0,
    not_before text COLLATE "C",
    last_error text COLLATE "C",
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE knowledge_gaps (
    id bigint PRIMARY KEY,
    query text COLLATE "C" NOT NULL,
    query_card_json text COLLATE "C" CHECK (query_card_json IS NULL OR query_card_json IS JSON),
    verdict text COLLATE "C" NOT NULL CHECK (verdict IN ('no_answer','weak_answer','conflicting')),
    status text COLLATE "C" NOT NULL DEFAULT 'open' CHECK (status IN ('open','exploring','filled','wont_fill')),
    filled_by_cards_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (filled_by_cards_json IS JSON),
    asked_count bigint NOT NULL DEFAULT 1,
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE history_entries (
    url text COLLATE "C" NOT NULL,
    title text COLLATE "C",
    visit_count bigint,
    last_visit_at text COLLATE "C",
    bundle_id text COLLATE "C",
    triage text COLLATE "C" NOT NULL DEFAULT 'pending' CHECK (triage IN ('pending','queued','not_relevant'))
);
CREATE TABLE browser_sessions (
    domain text COLLATE "C" PRIMARY KEY,
    platform text COLLATE "C",
    cookie_count bigint NOT NULL,
    earliest_expiry text COLLATE "C",
    has_local_storage bigint NOT NULL DEFAULT 0,
    bundle_id text COLLATE "C" NOT NULL,
    imported_at text COLLATE "C" NOT NULL,
    verified_at text COLLATE "C",
    login_state text COLLATE "C" NOT NULL DEFAULT 'unknown' CHECK (login_state IN ('logged_in','logged_out','checkpoint','unknown'))
);
CREATE TABLE budget_usage (
    platform text COLLATE "C" NOT NULL,
    window_kind text COLLATE "C" NOT NULL CHECK (window_kind IN ('minute','hour','day')),
    window_start text COLLATE "C" NOT NULL,
    count bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (platform, window_kind, window_start)
);
CREATE TABLE lessons (
    id bigint PRIMARY KEY,
    run_id bigint,
    skill text COLLATE "C" NOT NULL,
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('data_fix','vocabulary','few_shot','instruction','script_bug','platform_change','other')),
    observation text COLLATE "C" NOT NULL,
    evidence text COLLATE "C",
    proposal text COLLATE "C",
    status text COLLATE "C" NOT NULL DEFAULT 'open' CHECK (status IN ('open','applied','proposed','rejected','duplicate')),
    ref text COLLATE "C",
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE feedback (
    id bigint PRIMARY KEY,
    target_type text COLLATE "C" NOT NULL CHECK (target_type IN ('card','answer','person_match','dedup','person_skill','gap')),
    target_id text COLLATE "C" NOT NULL,
    rating bigint NOT NULL CHECK (rating IN (-1,0,1)),
    comment text COLLATE "C",
    status text COLLATE "C" NOT NULL DEFAULT 'open' CHECK (status IN ('open','handled')),
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE legacy_id_map (
    kind text COLLATE "C" NOT NULL,
    old_id text COLLATE "C" NOT NULL,
    new_id text COLLATE "C",
    PRIMARY KEY (kind, old_id)
);
CREATE TABLE embeddings (
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('card','segment','person','skill')),
    ref text COLLATE "C" NOT NULL,
    model text COLLATE "C" NOT NULL,
    dim bigint NOT NULL,
    text_hash text COLLATE "C" NOT NULL,
    vector bytea NOT NULL,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    seq bigint NOT NULL DEFAULT 0
);
CREATE TABLE segment_translations (
    content_id text COLLATE "C" NOT NULL,
    seq bigint NOT NULL,
    source_lang text COLLATE "C",
    text_en text COLLATE "C" NOT NULL,
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    PRIMARY KEY (content_id, seq)
);
CREATE TABLE seen_items (
    key text COLLATE "C" NOT NULL,
    platform text COLLATE "C" NOT NULL,
    kind text COLLATE "C",
    url text COLLATE "C",
    title text COLLATE "C",
    source_id text COLLATE "C",
    status text COLLATE "C" NOT NULL DEFAULT 'seen' CHECK (status IN ('seen','queued','fetched','skipped','failed')),
    note text COLLATE "C",
    times_seen bigint NOT NULL DEFAULT 1,
    first_seen text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    last_seen text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    run_id bigint
);
CREATE TABLE person_images (
    id bigint PRIMARY KEY,
    person_id text COLLATE "C" NOT NULL,
    kind text COLLATE "C" NOT NULL DEFAULT 'avatar' CHECK (kind IN ('avatar','banner','photo','logo')),
    platform text COLLATE "C",
    source_url text COLLATE "C" NOT NULL,
    path text COLLATE "C" NOT NULL,
    sha256 text COLLATE "C" NOT NULL,
    mime text COLLATE "C",
    width bigint,
    height bigint,
    bytes bigint,
    fetched_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    run_id bigint,
    UNIQUE (person_id, sha256)
);
CREATE TABLE person_links (
    id bigint PRIMARY KEY,
    person_id text COLLATE "C" NOT NULL,
    url text COLLATE "C" NOT NULL,
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('website','social','video','audio','newsletter','code','paper','scholar','wiki','course','book','store','other')),
    platform text COLLATE "C" NOT NULL DEFAULT '',
    handle text COLLATE "C",
    label text COLLATE "C",
    confidence double precision NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    match_status text COLLATE "C" NOT NULL DEFAULT 'confirmed' CHECK (match_status IN ('confirmed','needs_review','rejected')),
    evidence text COLLATE "C",
    source_id text COLLATE "C",
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    updated_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE vector_log (
    seq bigint PRIMARY KEY,
    mark bigint NOT NULL,
    kind text COLLATE "C",
    ref text COLLATE "C",
    model text COLLATE "C"
);
CREATE TABLE common_words (
    word text COLLATE "C" PRIMARY KEY,
    segments bigint NOT NULL,
    upto_id bigint NOT NULL,
    counted_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE leases (
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('queue', 'content')),
    ref text COLLATE "C" NOT NULL,
    number bigint NOT NULL CHECK (number > 0),
    hand_outs bigint NOT NULL CHECK (hand_outs >= 0),
    run_id bigint,
    ends_at text COLLATE "C" NOT NULL,
    result text COLLATE "C",
    answer_json text COLLATE "C" CHECK (answer_json IS NULL OR answer_json IS JSON)
);
CREATE TABLE mentions (
    id bigint PRIMARY KEY,
    content_id text COLLATE "C" NOT NULL,
    subject text COLLATE "C" NOT NULL,
    role text COLLATE "C" NOT NULL,
    said_json text COLLATE "C" NOT NULL CHECK (said_json IS JSON),
    status text COLLATE "C" NOT NULL DEFAULT 'open' CHECK (status IN ('open','linked','review','no_person')),
    person_id text COLLATE "C",
    proof text COLLATE "C",
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    CHECK ((status = 'linked') = (person_id IS NOT NULL))
);
CREATE TABLE mention_keys (
    key text COLLATE "C" NOT NULL,
    mention_id bigint NOT NULL
);
CREATE TABLE page_accounts (
    key text COLLATE "C" NOT NULL,
    content_id text COLLATE "C" NOT NULL
);
CREATE TABLE person_reviews (
    id bigint PRIMARY KEY,
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('mention','appearance','link')),
    subject text COLLATE "C" NOT NULL,
    source text COLLATE "C",
    said_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (said_json IS JSON),
    candidates_json text COLLATE "C" NOT NULL DEFAULT '[]' CHECK (candidates_json IS JSON),
    why text COLLATE "C",
    points bigint NOT NULL DEFAULT 0,
    status text COLLATE "C" NOT NULL DEFAULT 'open' CHECK (status IN ('open','owner','settled')),
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE person_review_keys (
    key text COLLATE "C" NOT NULL,
    review_id bigint NOT NULL
);
CREATE TABLE person_decisions (
    id bigint PRIMARY KEY,
    review_id bigint NOT NULL,
    answer text COLLATE "C" NOT NULL CHECK (answer IN ('same','new','not_same','no_person','owner')),
    person_id text COLLATE "C",
    reason text COLLATE "C" NOT NULL CHECK (TRIM(reason) <> ''),
    quote text COLLATE "C" NOT NULL,
    by text COLLATE "C" NOT NULL CHECK (by IN ('agent','owner')),
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    removed_at text COLLATE "C",
    proposed text COLLATE "C" CHECK (proposed IS NULL OR proposed IN ('same','new','not_same','no_person') AND answer = 'owner' AND by = 'agent'),
    ground text COLLATE "C" CHECK (ground IN ('page','link','detail','id','name','other-id','not-true','company','parody')),
    seconds bigint CHECK (seconds BETWEEN 0 AND 300)
);
CREATE TABLE person_names (
    person_id text COLLATE "C" NOT NULL,
    name text COLLATE "C" NOT NULL
);
CREATE TABLE name_words (
    word text COLLATE "C" NOT NULL,
    person_id text COLLATE "C" NOT NULL,
    name text COLLATE "C" NOT NULL
);
CREATE TABLE person_calls (
    call text COLLATE "C" PRIMARY KEY,
    person_id text COLLATE "C" NOT NULL
);
CREATE TABLE person_merges (
    id bigint PRIMARY KEY,
    src text COLLATE "C" NOT NULL,
    dst text COLLATE "C" NOT NULL,
    by text COLLATE "C" NOT NULL CHECK (by IN ('agent','owner')),
    why text COLLATE "C" NOT NULL,
    src_updated_at text COLLATE "C" NOT NULL,
    last_decision bigint NOT NULL,
    run_id bigint,
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    undone_at text COLLATE "C",
    undone_by text COLLATE "C" CHECK (undone_by IN ('agent','owner')),
    CHECK (src <> dst)
);
CREATE TABLE person_merge_rows (
    merge_id bigint NOT NULL,
    tab text COLLATE "C" NOT NULL,
    key text COLLATE "C" NOT NULL,
    back bigint NOT NULL DEFAULT 0 CHECK (back IN (0, 1))
);
CREATE TABLE forgotten (
    mark text COLLATE "C" PRIMARY KEY,
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('content','person')),
    done bigint NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE forget_salt (
    one bigint PRIMARY KEY CHECK (one = 1),
    salt bytea NOT NULL
);
CREATE TABLE forget_work (
    mark text COLLATE "C" PRIMARY KEY,
    work_json text COLLATE "C" NOT NULL CHECK (work_json IS JSON)
);
CREATE TABLE card_suspensions (
    id bigint PRIMARY KEY,
    card_id bigint NOT NULL,
    why text COLLATE "C" NOT NULL,
    suspended_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    ended_at text COLLATE "C"
);
CREATE TABLE card_citations (
    id bigint PRIMARY KEY,
    card_id bigint NOT NULL,
    content_id text COLLATE "C" NOT NULL,
    segment_seq bigint,
    locator_json text COLLATE "C" NOT NULL DEFAULT '{}' CHECK (locator_json IS JSON),
    person_id text COLLATE "C",
    author_handle text COLLATE "C",
    speaker_role text COLLATE "C" CHECK (speaker_role IN ('owner','guest','host','co_host','author','co_author', 'commenter','member','unknown')),
    attribution_confidence double precision NOT NULL DEFAULT 1.0,
    quote text COLLATE "C" NOT NULL,
    quote_verified bigint NOT NULL DEFAULT 1,
    stance text COLLATE "C" NOT NULL DEFAULT 'supports' CHECK (stance IN ('supports','refines','disputes')),
    run_id bigint,
    added_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    evidence_level text COLLATE "C" NOT NULL DEFAULT 'claimed' CHECK (evidence_level IN ('anecdotal','claimed','backtested','audited')),
    said_on text COLLATE "C" NOT NULL DEFAULT fsh.today(),
    withdrawn_at text COLLATE "C",
    UNIQUE (card_id, content_id, segment_seq)
);
CREATE TABLE quote_states (
    id bigint PRIMARY KEY,
    citation_id bigint NOT NULL,
    at text COLLATE "C" NOT NULL,
    said_on text COLLATE "C" NOT NULL,
    person_id text COLLATE "C",
    stance text COLLATE "C" NOT NULL,
    evidence_level text COLLATE "C" NOT NULL,
    kind text COLLATE "C" NOT NULL,
    live bigint NOT NULL CHECK (live IN (0, 1))
);
CREATE TABLE contradictions (
    id bigint PRIMARY KEY,
    card_a bigint NOT NULL,
    card_b bigint NOT NULL,
    CHECK (card_a < card_b),
    UNIQUE (card_a, card_b)
);
CREATE TABLE contradiction_moves (
    id bigint PRIMARY KEY,
    contradiction_id bigint NOT NULL,
    state text COLLATE "C" NOT NULL CHECK (state IN ('open','explained','withdrawn')),
    by text COLLATE "C" NOT NULL CHECK (by IN ('agent','owner')),
    reason text COLLATE "C" NOT NULL,
    when_a text COLLATE "C",
    when_b text COLLATE "C",
    added bigint NOT NULL DEFAULT 0 CHECK (added BETWEEN 0 AND 3),
    gap_id bigint,
    run_id bigint,
    at text COLLATE "C" NOT NULL DEFAULT fsh.now()
);
CREATE TABLE dedup_decisions (
    id bigint PRIMARY KEY,
    fingerprint text COLLATE "C" NOT NULL UNIQUE,
    new_card_json text COLLATE "C" NOT NULL CHECK (new_card_json IS JSON),
    candidate_ids_json text COLLATE "C" NOT NULL CHECK (candidate_ids_json IS JSON),
    decision text COLLATE "C" NOT NULL CHECK (decision IN ('same','refines','related','contradicts','new','disputes')),
    target_card bigint,
    result_card bigint NOT NULL,
    rationale text COLLATE "C" NOT NULL,
    produced_by text COLLATE "C" NOT NULL,
    run_id bigint,
    reviewed text COLLATE "C" CHECK (reviewed IN ('agreed','overturned')),
    review_note text COLLATE "C",
    created_at text COLLATE "C" NOT NULL DEFAULT fsh.now(),
    transformer_version text COLLATE "C"
);
CREATE TABLE browser_texts (
    content_id text COLLATE "C" PRIMARY KEY,
    site text COLLATE "C" NOT NULL,
    steps_version bigint NOT NULL,
    session bigint,
    read_at text COLLATE "C" NOT NULL
);
CREATE TABLE agent_sessions (
    id bigint PRIMARY KEY,
    run_id bigint,
    kind text COLLATE "C" NOT NULL CHECK (kind IN ('read','cards')),
    site text COLLATE "C",
    content_id text COLLATE "C",
    task text COLLATE "C",
    program text COLLATE "C" NOT NULL,
    program_version text COLLATE "C" NOT NULL,
    model text COLLATE "C" NOT NULL,
    prompt_version text COLLATE "C" NOT NULL,
    started_at text COLLATE "C" NOT NULL,
    finished_at text COLLATE "C",
    result text COLLATE "C" CHECK (result IN ('found','nothing_new','not_readable','cards','no_cards')),
    stopped text COLLATE "C",
    items bigint NOT NULL DEFAULT 0,
    calls bigint NOT NULL DEFAULT 0,
    refused bigint NOT NULL DEFAULT 0,
    blocked bigint NOT NULL DEFAULT 0
);

-- A rule for one row each, as in SQLite. An entry of an index has room for 2.7 kB, and an address can be longer: `entry` makes a long text short, and the
-- index by hash finds it by its whole text.
CREATE UNIQUE INDEX person_aliases_once ON person_aliases (fsh.entry(alias_key), platform);
CREATE INDEX person_aliases_alias_key ON person_aliases USING hash (alias_key);
CREATE UNIQUE INDEX explore_queue_once ON explore_queue (fsh.entry(target), platform, action);
CREATE INDEX explore_queue_target ON explore_queue USING hash (target);
CREATE UNIQUE INDEX history_entries_once ON history_entries (fsh.entry(url));
CREATE INDEX history_entries_url ON history_entries USING hash (url);
CREATE UNIQUE INDEX embeddings_once ON embeddings (kind, fsh.entry(ref), model);
CREATE INDEX embeddings_ref ON embeddings USING hash (ref);
CREATE UNIQUE INDEX seen_items_once ON seen_items (fsh.entry(key));
CREATE INDEX seen_items_key ON seen_items USING hash (key);
CREATE UNIQUE INDEX person_links_once ON person_links (person_id, fsh.entry(url));
CREATE INDEX person_links_url ON person_links USING hash (url);
CREATE UNIQUE INDEX leases_once ON leases (kind, fsh.entry(ref));
CREATE INDEX leases_ref ON leases USING hash (ref);
CREATE UNIQUE INDEX mentions_once ON mentions (content_id, fsh.entry(subject));
CREATE INDEX mentions_subject ON mentions USING hash (subject);
CREATE UNIQUE INDEX mention_keys_once ON mention_keys (fsh.entry(key), mention_id);
CREATE INDEX mention_keys_key ON mention_keys USING hash (key);
CREATE UNIQUE INDEX page_accounts_once ON page_accounts (fsh.entry(key), content_id);
CREATE INDEX page_accounts_key ON page_accounts USING hash (key);
CREATE UNIQUE INDEX person_reviews_once ON person_reviews (kind, fsh.entry(subject));
CREATE INDEX person_reviews_subject ON person_reviews USING hash (subject);
CREATE UNIQUE INDEX person_review_keys_once ON person_review_keys (fsh.entry(key), review_id);
CREATE INDEX person_review_keys_key ON person_review_keys USING hash (key);
CREATE UNIQUE INDEX person_names_once ON person_names (person_id, fsh.entry(name));
CREATE INDEX person_names_name ON person_names USING hash (name);
CREATE UNIQUE INDEX name_words_once ON name_words (fsh.entry(word), person_id, fsh.entry(name));
CREATE INDEX name_words_word ON name_words USING hash (word);
CREATE INDEX name_words_name ON name_words USING hash (name);
CREATE UNIQUE INDEX person_merge_rows_once ON person_merge_rows (merge_id, tab, fsh.entry(key));
CREATE INDEX person_merge_rows_key ON person_merge_rows USING hash (key);

CREATE INDEX idx_contents_user ON legacy_contents(user_id);
CREATE INDEX idx_contents_platform ON legacy_contents(platform);
CREATE INDEX idx_hypotheses_content ON legacy_hypotheses(content_id);
CREATE INDEX idx_hypotheses_user ON legacy_hypotheses(user_id);
CREATE INDEX idx_hypotheses_category ON legacy_hypotheses(category);
CREATE INDEX idx_hypotheses_direction ON legacy_hypotheses(direction);
CREATE INDEX idx_skills_type ON legacy_skills(skill_type);
CREATE INDEX idx_sources_platform ON sources(platform);
CREATE INDEX idx_sources_person ON sources(person_id);
CREATE INDEX idx_contents_source ON contents(source_id);
CREATE INDEX idx_contents_status ON contents(process_status);
CREATE INDEX idx_contents_hash ON contents(content_hash);
CREATE INDEX idx_contents_person ON contents(person_id);
CREATE INDEX idx_segments_person ON content_segments(person_id);
CREATE INDEX idx_alias_person ON person_aliases(person_id);
CREATE INDEX idx_cards_status ON knowledge_cards(status);
CREATE INDEX idx_cards_category ON knowledge_cards(category);
CREATE INDEX idx_embeddings_model ON embeddings(model, kind);
CREATE INDEX idx_seen_platform ON seen_items(platform, status);
CREATE INDEX idx_seen_source ON seen_items(source_id);
CREATE INDEX idx_person_images_person ON person_images(person_id, kind);
CREATE INDEX idx_persons_profession ON persons(profession);
CREATE INDEX idx_person_links_person ON person_links(person_id);
CREATE INDEX idx_person_links_platform ON person_links(platform);
CREATE INDEX idx_embeddings_seq ON embeddings(model, kind, seq);
CREATE INDEX idx_embeddings_live ON embeddings(model, kind) WHERE length(vector) > 0;
CREATE INDEX idx_leases_run ON leases(run_id) WHERE result IS NULL;
CREATE INDEX idx_mentions_person ON mentions(person_id) WHERE person_id IS NOT NULL;
CREATE INDEX idx_person_reviews_best ON person_reviews(status, points DESC, id);
CREATE INDEX idx_person_decisions_review ON person_decisions(review_id);
CREATE INDEX idx_person_decisions_person ON person_decisions(person_id) WHERE person_id IS NOT NULL;
CREATE UNIQUE INDEX idx_person_merges_src ON person_merges(src) WHERE undone_at IS NULL;
CREATE INDEX idx_person_merge_rows_key ON person_merge_rows(tab, key);
CREATE UNIQUE INDEX idx_card_suspensions_card ON card_suspensions(card_id) WHERE ended_at IS NULL;
CREATE INDEX idx_citations_card ON card_citations(card_id, withdrawn_at, stance, said_on, content_id, person_id);
CREATE INDEX idx_citations_person ON card_citations(person_id);
CREATE INDEX idx_citations_content ON card_citations(content_id);
CREATE INDEX idx_citations_person_card ON card_citations(person_id, card_id, withdrawn_at, stance, said_on, content_id);
CREATE INDEX idx_quote_states_citation ON quote_states(citation_id, id, person_id);
CREATE INDEX idx_quote_states_doubt ON quote_states(citation_id) WHERE person_id IS NULL;
CREATE INDEX idx_persons_merged_into ON persons(merged_into) WHERE merged_into IS NOT NULL;
CREATE INDEX idx_contradictions_b ON contradictions(card_b, card_a);
CREATE INDEX idx_contradiction_moves ON contradiction_moves(contradiction_id, id);
CREATE INDEX idx_cards_merged_into ON knowledge_cards(merged_into) WHERE merged_into IS NOT NULL;
CREATE INDEX idx_cards_gone ON knowledge_cards(id) WHERE status <> 'active';
CREATE INDEX idx_links_from ON card_links(from_card, to_card, relation, created_at);
CREATE INDEX idx_links_to ON card_links(to_card, from_card, relation, created_at);
CREATE INDEX idx_decisions_result ON dedup_decisions(result_card);
CREATE INDEX idx_browser_texts_site ON browser_texts (site);
CREATE INDEX idx_agent_sessions_content ON agent_sessions (content_id);

ALTER TABLE legacy_contents ADD FOREIGN KEY (user_id) REFERENCES legacy_users(id) ON DELETE CASCADE DEFERRABLE;
ALTER TABLE legacy_hypotheses ADD FOREIGN KEY (content_id) REFERENCES legacy_contents(id) ON DELETE CASCADE DEFERRABLE;
ALTER TABLE legacy_hypotheses ADD FOREIGN KEY (user_id) REFERENCES legacy_users(id) ON DELETE CASCADE DEFERRABLE;
ALTER TABLE legacy_skills ADD FOREIGN KEY (user_id) REFERENCES legacy_users(id) ON DELETE CASCADE DEFERRABLE;
ALTER TABLE agent_runs ADD FOREIGN KEY (parent_run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE sources ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE contents ADD FOREIGN KEY (source_id) REFERENCES sources(id) DEFERRABLE;
ALTER TABLE contents ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE contents ADD FOREIGN KEY (parent_content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE contents ADD FOREIGN KEY (duplicate_of) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE content_segments ADD FOREIGN KEY (content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE content_segments ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE persons ADD FOREIGN KEY (merged_into) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_aliases ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_appearances ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_appearances ADD FOREIGN KEY (content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE person_appearances ADD FOREIGN KEY (source_id) REFERENCES sources(id) DEFERRABLE;
ALTER TABLE person_appearances ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE vocabulary ADD FOREIGN KEY (broader) REFERENCES vocabulary(term) DEFERRABLE;
ALTER TABLE vocabulary ADD FOREIGN KEY (merged_into) REFERENCES vocabulary(term) DEFERRABLE;
ALTER TABLE vocabulary ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE knowledge_cards ADD FOREIGN KEY (merged_into) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE knowledge_cards ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE card_links ADD FOREIGN KEY (from_card) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE card_links ADD FOREIGN KEY (to_card) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE card_links ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE card_history ADD FOREIGN KEY (card_id) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE card_history ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE person_skills ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_skills ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE explore_queue ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE knowledge_gaps ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE lessons ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE segment_translations ADD FOREIGN KEY (content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE segment_translations ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE seen_items ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE person_images ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_images ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE person_links ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_links ADD FOREIGN KEY (source_id) REFERENCES sources(id) DEFERRABLE;
ALTER TABLE person_links ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE leases ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE mentions ADD FOREIGN KEY (content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE mentions ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE mentions ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE mention_keys ADD FOREIGN KEY (mention_id) REFERENCES mentions(id) DEFERRABLE;
ALTER TABLE page_accounts ADD FOREIGN KEY (content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE person_reviews ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE person_review_keys ADD FOREIGN KEY (review_id) REFERENCES person_reviews(id) DEFERRABLE;
ALTER TABLE person_decisions ADD FOREIGN KEY (review_id) REFERENCES person_reviews(id) DEFERRABLE;
ALTER TABLE person_decisions ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE person_names ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE name_words ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_calls ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_merges ADD FOREIGN KEY (src) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_merges ADD FOREIGN KEY (dst) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE person_merges ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE person_merge_rows ADD FOREIGN KEY (merge_id) REFERENCES person_merges(id) DEFERRABLE;
ALTER TABLE forget_work ADD FOREIGN KEY (mark) REFERENCES forgotten(mark) DEFERRABLE;
ALTER TABLE card_suspensions ADD FOREIGN KEY (card_id) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE card_citations ADD FOREIGN KEY (card_id) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE card_citations ADD FOREIGN KEY (content_id) REFERENCES contents(id) DEFERRABLE;
ALTER TABLE card_citations ADD FOREIGN KEY (person_id) REFERENCES persons(id) DEFERRABLE;
ALTER TABLE card_citations ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE quote_states ADD FOREIGN KEY (citation_id) REFERENCES card_citations(id) DEFERRABLE;
ALTER TABLE contradictions ADD FOREIGN KEY (card_a) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE contradictions ADD FOREIGN KEY (card_b) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE contradiction_moves ADD FOREIGN KEY (contradiction_id) REFERENCES contradictions(id) DEFERRABLE;
ALTER TABLE contradiction_moves ADD FOREIGN KEY (gap_id) REFERENCES knowledge_gaps(id) DEFERRABLE;
ALTER TABLE contradiction_moves ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE dedup_decisions ADD FOREIGN KEY (target_card) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE dedup_decisions ADD FOREIGN KEY (result_card) REFERENCES knowledge_cards(id) DEFERRABLE;
ALTER TABLE dedup_decisions ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) DEFERRABLE;
ALTER TABLE browser_texts ADD FOREIGN KEY (content_id) REFERENCES contents(id) ON DELETE CASCADE DEFERRABLE;
ALTER TABLE agent_sessions ADD FOREIGN KEY (run_id) REFERENCES agent_runs(id) ON DELETE SET NULL DEFERRABLE;
ALTER TABLE agent_sessions ADD FOREIGN KEY (content_id) REFERENCES contents(id) ON DELETE SET NULL DEFERRABLE;

-- --- the word index: its tables -----------------------------------------------------------------------------------------------

CREATE TABLE segments_fts (rowid bigint PRIMARY KEY, words text[] COLLATE "C", size bigint);
CREATE TABLE person_skills_fts (rowid bigint PRIMARY KEY, words text[] COLLATE "C", size bigint);
CREATE TABLE persons_fts (rowid bigint PRIMARY KEY, person_id text COLLATE "C", names text COLLATE "C", bio text COLLATE "C", words text[] COLLATE "C", size bigint);
CREATE TABLE vocabulary_fts (rowid bigint PRIMARY KEY, term text COLLATE "C", label text COLLATE "C", aliases text COLLATE "C", definition text COLLATE "C", words text[] COLLATE "C", size bigint);
CREATE TABLE knowledge_cards_fts (rowid bigint PRIMARY KEY, subject text COLLATE "C", claim text COLLATE "C", conditions text COLLATE "C", terms text COLLATE "C", aliases text COLLATE "C",
    entities text COLLATE "C", quotes text COLLATE "C", words text[] COLLATE "C", size bigint);
CREATE INDEX persons_fts_person ON persons_fts (person_id);
CREATE INDEX segments_fts_words ON segments_fts USING gin (words);
CREATE INDEX segments_fts_waiting ON segments_fts (rowid) WHERE words IS NULL;
CREATE INDEX person_skills_fts_words ON person_skills_fts USING gin (words);
CREATE INDEX person_skills_fts_waiting ON person_skills_fts (rowid) WHERE words IS NULL;
CREATE INDEX persons_fts_words ON persons_fts USING gin (words);
CREATE INDEX persons_fts_waiting ON persons_fts (rowid) WHERE words IS NULL;
CREATE INDEX vocabulary_fts_words ON vocabulary_fts USING gin (words);
CREATE INDEX vocabulary_fts_waiting ON vocabulary_fts (rowid) WHERE words IS NULL;
CREATE INDEX knowledge_cards_fts_words ON knowledge_cards_fts USING gin (words);
CREATE INDEX knowledge_cards_fts_waiting ON knowledge_cards_fts (rowid) WHERE words IS NULL;

-- --- views -------------------------------------------------------------------------------------------------------------------

CREATE VIEW card_backing AS SELECT * FROM card_citations WHERE withdrawn_at IS NULL AND stance <> 'disputes';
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
CREATE VIEW quote_now AS
SELECT c.id AS citation_id, c.card_id, c.content_id, c.said_on, CASE WHEN COALESCE(
           (SELECT bool_or(a.match_status = 'confirmed') FROM person_appearances a WHERE a.content_id = c.content_id AND a.person_id IN (
                WITH RECURSIVE f(id) AS (SELECT c.person_id UNION SELECT p.id FROM f JOIN persons p ON p.merged_into = f.id) SELECT id FROM f)),
           (SELECT bool_or(a.match_status = 'confirmed') FROM contents t JOIN person_appearances a ON a.source_id = t.source_id AND a.content_id IS NULL WHERE t.id = c.content_id AND a.person_id IN (
                WITH RECURSIVE f(id) AS (SELECT c.person_id UNION SELECT p.id FROM f JOIN persons p ON p.merged_into = f.id) SELECT id FROM f)))
       THEN c.person_id END AS person_id, c.stance, c.evidence_level, k.kind, (c.withdrawn_at IS NULL)::int::bigint AS live
FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id;

-- --- numbers of rows -----------------------------------------------------------------------------------------------------------
-- A number is given once and never again, also when its row went or its transaction ended without a row that stays: as AUTOINCREMENT does.

CREATE TABLE fsh_numbers (tab text COLLATE "C" PRIMARY KEY, last bigint NOT NULL);
CREATE FUNCTION fsh_number() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF NEW.id IS NULL THEN UPDATE fsh_numbers SET last = last + 1 WHERE tab = TG_TABLE_NAME RETURNING last INTO NEW.id;
    ELSE UPDATE fsh_numbers SET last = NEW.id WHERE tab = TG_TABLE_NAME AND last < NEW.id; END IF;
    RETURN NEW; END $$;
CREATE FUNCTION fsh_number_seq() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF NEW.seq IS NULL THEN UPDATE fsh_numbers SET last = last + 1 WHERE tab = TG_TABLE_NAME RETURNING last INTO NEW.seq;
    ELSE UPDATE fsh_numbers SET last = NEW.seq WHERE tab = TG_TABLE_NAME AND last < NEW.seq; END IF;
    RETURN NEW; END $$;

INSERT INTO fsh_numbers (tab, last) VALUES ('fsh_writes', 0), ('legacy_hypotheses', 0), ('legacy_skills', 0), ('agent_runs', 0), ('content_segments', 0), ('person_appearances', 0), ('knowledge_cards', 0), ('card_history', 0), ('person_skills', 0), ('explore_queue', 0), ('knowledge_gaps', 0), ('lessons', 0), ('feedback', 0), ('person_images', 0), ('person_links', 0), ('vector_log', 0), ('mentions', 0), ('person_reviews', 0), ('person_decisions', 0), ('person_merges', 0), ('card_suspensions', 0), ('card_citations', 0), ('quote_states', 0), ('contradictions', 0), ('contradiction_moves', 0), ('dedup_decisions', 0), ('agent_sessions', 0);
CREATE TRIGGER fsh_number BEFORE INSERT ON legacy_hypotheses FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON legacy_skills FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON agent_runs FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON content_segments FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_appearances FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON knowledge_cards FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON card_history FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_skills FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON explore_queue FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON knowledge_gaps FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON lessons FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON feedback FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_images FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_links FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON vector_log FOR EACH ROW EXECUTE FUNCTION fsh_number_seq();
CREATE TRIGGER fsh_number BEFORE INSERT ON mentions FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_reviews FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_decisions FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON person_merges FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON card_suspensions FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON card_citations FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON quote_states FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON contradictions FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON contradiction_moves FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON dedup_decisions FOR EACH ROW EXECUTE FUNCTION fsh_number();
CREATE TRIGGER fsh_number BEFORE INSERT ON agent_sessions FOR EACH ROW EXECUTE FUNCTION fsh_number();
-- Two tables without a number of their own have the one that SQLite calls `rowid`: one more than the highest.
CREATE FUNCTION person_aliases_rowid() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN NEW.rowid := COALESCE((SELECT MAX(rowid) FROM person_aliases), 0) + 1; RETURN NEW; END $$;
CREATE FUNCTION vocabulary_rowid() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN NEW.rowid := COALESCE((SELECT MAX(rowid) FROM vocabulary), 0) + 1; RETURN NEW; END $$;
CREATE TRIGGER fsh_rowid BEFORE INSERT ON person_aliases FOR EACH ROW WHEN (NEW.rowid IS NULL) EXECUTE FUNCTION person_aliases_rowid();
CREATE TRIGGER fsh_rowid BEFORE INSERT ON vocabulary FOR EACH ROW WHEN (NEW.rowid IS NULL) EXECUTE FUNCTION vocabulary_rowid();

-- --- the word index follows its texts ----------------------------------------------------------------------------------------------

CREATE FUNCTION index_card(card bigint) RETURNS void LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    DELETE FROM knowledge_cards_fts WHERE rowid = card;
    INSERT INTO knowledge_cards_fts (rowid, subject, claim, conditions, terms, aliases, entities, quotes)
    SELECT k.id, k.subject, k.claim,
        COALESCE((SELECT string_agg(value, ' ; ') FROM json_each(k.conditions_json)), ''),
        COALESCE((SELECT string_agg(value, ' ')   FROM json_each(k.terms_json)), ''),
        COALESCE((SELECT string_agg(value, ' ; ') FROM json_each(k.aliases_json)), ''),
        COALESCE((SELECT string_agg(value, ' ')   FROM json_each(k.entities_json)), ''),
        COALESCE((SELECT string_agg(quote, ' ; ' ORDER BY withdrawn_at NULLS FIRST, stance, said_on, content_id, person_id NULLS FIRST, id) FROM card_citations WHERE card_id = k.id), '')
    FROM knowledge_cards k WHERE k.id = card; END $$;
CREATE FUNCTION index_person(person text) RETURNS void LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    DELETE FROM persons_fts WHERE person_id = person;
    INSERT INTO persons_fts (rowid, person_id, names, bio)
    SELECT COALESCE((SELECT MAX(rowid) FROM persons_fts), 0) + 1, p.id,
        p.canonical_name || ' ' || COALESCE(p.moniker, '') || ' ' || COALESCE((SELECT string_agg(alias, ' ' ORDER BY rowid) FROM person_aliases WHERE person_id = p.id), ''), COALESCE(p.bio, '')
    FROM persons p WHERE p.id = person; END $$;

CREATE FUNCTION cards_fts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP <> 'INSERT' THEN DELETE FROM knowledge_cards_fts WHERE rowid = OLD.id; END IF;
    IF TG_OP <> 'DELETE' THEN PERFORM index_card(NEW.id); END IF;
    RETURN NULL; END $$;
CREATE TRIGGER cards_fts AFTER INSERT OR UPDATE OR DELETE ON knowledge_cards FOR EACH ROW EXECUTE FUNCTION cards_fts();
CREATE FUNCTION citations_fts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP = 'UPDATE' AND OLD.card_id <> NEW.card_id THEN PERFORM index_card(OLD.card_id); END IF;
    PERFORM index_card(NEW.card_id);
    RETURN NULL; END $$;
CREATE TRIGGER citations_fts AFTER INSERT OR UPDATE OF card_id, quote ON card_citations FOR EACH ROW EXECUTE FUNCTION citations_fts();
CREATE FUNCTION people_fts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP <> 'INSERT' THEN DELETE FROM persons_fts WHERE person_id = OLD.id; END IF;
    IF TG_OP <> 'DELETE' THEN PERFORM index_person(NEW.id); END IF;
    RETURN NULL; END $$;
CREATE TRIGGER people_fts AFTER INSERT OR UPDATE OR DELETE ON persons FOR EACH ROW EXECUTE FUNCTION people_fts();
CREATE FUNCTION aliases_fts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM index_person(CASE TG_OP WHEN 'DELETE' THEN OLD.person_id ELSE NEW.person_id END);
    RETURN NULL; END $$;
CREATE TRIGGER aliases_fts AFTER INSERT OR DELETE ON person_aliases FOR EACH ROW EXECUTE FUNCTION aliases_fts();
CREATE FUNCTION terms_fts() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP <> 'INSERT' THEN DELETE FROM vocabulary_fts WHERE rowid = OLD.rowid; END IF;
    IF TG_OP <> 'DELETE' THEN
        INSERT INTO vocabulary_fts (rowid, term, label, aliases, definition)
        VALUES (NEW.rowid, NEW.term, NEW.label, COALESCE((SELECT string_agg(value, ' ; ') FROM json_each(NEW.aliases_json)), ''), COALESCE(NEW.definition, ''));
    END IF;
    RETURN NULL; END $$;
CREATE TRIGGER terms_fts AFTER INSERT OR UPDATE OR DELETE ON vocabulary FOR EACH ROW EXECUTE FUNCTION terms_fts();
-- The texts of these two stay in their tables.
CREATE FUNCTION segments_words() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP <> 'INSERT' THEN DELETE FROM segments_fts WHERE rowid = OLD.id; END IF;
    IF TG_OP <> 'DELETE' THEN INSERT INTO segments_fts (rowid) VALUES (NEW.id); END IF;
    RETURN NULL; END $$;
CREATE TRIGGER segments_words AFTER INSERT OR UPDATE OF text OR DELETE ON content_segments FOR EACH ROW EXECUTE FUNCTION segments_words();
CREATE FUNCTION person_skills_words() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP <> 'INSERT' THEN DELETE FROM person_skills_fts WHERE rowid = OLD.id; END IF;
    IF TG_OP <> 'DELETE' THEN INSERT INTO person_skills_fts (rowid) VALUES (NEW.id); END IF;
    RETURN NULL; END $$;
CREATE TRIGGER person_skills_words AFTER INSERT OR UPDATE OR DELETE ON person_skills FOR EACH ROW EXECUTE FUNCTION person_skills_words();

-- --- the number of a vector, which rises with every change ---------------------------------------------------------------------------

CREATE FUNCTION embeddings_seq() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF TG_OP = 'DELETE' THEN
        INSERT INTO vector_log (mark, kind, ref, model) VALUES (random(), OLD.kind, OLD.ref, OLD.model);
        RETURN NULL;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        INSERT INTO vector_log (mark, kind, ref, model) SELECT random(), OLD.kind, OLD.ref, OLD.model WHERE OLD.kind <> NEW.kind OR OLD.ref <> NEW.ref OR OLD.model <> NEW.model;
    END IF;
    INSERT INTO vector_log (mark) VALUES (random());
    UPDATE embeddings SET seq = (SELECT MAX(seq) FROM vector_log) WHERE kind = NEW.kind AND ref = NEW.ref AND model = NEW.model;
    RETURN NULL; END $$;
CREATE TRIGGER embeddings_seq AFTER INSERT OR UPDATE OF kind, ref, model, dim, text_hash, vector OR DELETE ON embeddings FOR EACH ROW EXECUTE FUNCTION embeddings_seq();

-- --- what a quote was on each day ------------------------------------------------------------------------------------------------------

CREATE FUNCTION quote_changed(one bigint, moment text) RETURNS void LANGUAGE sql SET search_path = fsh, pg_catalog, pg_temp AS $$
    INSERT INTO quote_states (citation_id, at, said_on, person_id, stance, evidence_level, kind, live)
    SELECT one, GREATEST(moment, COALESCE((SELECT at FROM quote_states WHERE citation_id = one ORDER BY id DESC LIMIT 1), '')), said_on, person_id, stance, evidence_level, kind, live
    FROM quote_now WHERE citation_id = one $$;
CREATE FUNCTION quote_states_ai() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN PERFORM quote_changed(NEW.id, NEW.added_at); RETURN NULL; END $$;
CREATE TRIGGER quote_states_ai AFTER INSERT ON card_citations FOR EACH ROW EXECUTE FUNCTION quote_states_ai();
CREATE FUNCTION quote_states_au() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF NOT (OLD.person_id IS DISTINCT FROM NEW.person_id AND OLD.card_id = NEW.card_id AND OLD.stance = NEW.stance AND OLD.evidence_level = NEW.evidence_level
            AND OLD.said_on = NEW.said_on AND OLD.withdrawn_at IS NOT DISTINCT FROM NEW.withdrawn_at
            AND EXISTS (SELECT 1 FROM person_merges m WHERE m.undone_at IS NULL AND m.src IN (OLD.person_id, NEW.person_id) AND m.dst IN (OLD.person_id, NEW.person_id))) THEN
        PERFORM quote_changed(NEW.id, now());
    END IF;
    RETURN NULL; END $$;
CREATE TRIGGER quote_states_au AFTER UPDATE OF card_id, person_id, stance, evidence_level, said_on, withdrawn_at ON card_citations FOR EACH ROW EXECUTE FUNCTION quote_states_au();
CREATE FUNCTION quote_states_kind() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE one bigint; BEGIN
    FOR one IN SELECT id FROM card_citations WHERE card_id = NEW.id ORDER BY id LOOP PERFORM quote_changed(one, now()); END LOOP;
    RETURN NULL; END $$;
CREATE TRIGGER quote_states_kind AFTER UPDATE OF kind ON knowledge_cards FOR EACH ROW WHEN (OLD.kind <> NEW.kind) EXECUTE FUNCTION quote_states_kind();
-- Of the quotes in these texts, those whose speaker is known now and was not before, or the other way round.
CREATE FUNCTION quotes_of(texts text[]) RETURNS void LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE one bigint; BEGIN
    FOR one IN SELECT n.citation_id FROM quote_now n JOIN quote_states s ON s.id = (SELECT MAX(id) FROM quote_states WHERE citation_id = n.citation_id)
               WHERE n.content_id = ANY(texts) AND (n.person_id IS NULL) <> (s.person_id IS NULL) ORDER BY n.citation_id LOOP PERFORM quote_changed(one, now()); END LOOP; END $$;
CREATE FUNCTION quote_states_link() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE link person_appearances := CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END; BEGIN
    PERFORM quotes_of(CASE WHEN link.content_id IS NOT NULL THEN ARRAY[link.content_id] ELSE ARRAY(SELECT id FROM contents WHERE source_id = link.source_id) END);
    RETURN NULL; END $$;
CREATE TRIGGER quote_states_link AFTER INSERT OR DELETE ON person_appearances FOR EACH ROW EXECUTE FUNCTION quote_states_link();
CREATE TRIGGER quote_states_link_au AFTER UPDATE OF match_status ON person_appearances FOR EACH ROW WHEN (OLD.match_status <> NEW.match_status) EXECUTE FUNCTION quote_states_link();
CREATE FUNCTION quote_states_source() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN PERFORM quotes_of(ARRAY[NEW.id]); RETURN NULL; END $$;
CREATE TRIGGER quote_states_source AFTER UPDATE OF source_id ON contents FOR EACH ROW WHEN (OLD.source_id IS DISTINCT FROM NEW.source_id) EXECUTE FUNCTION quote_states_source();


-- --- names from outside ---------------------------------------------------------------------------------------------------------------
-- A name or title of a text that the browser has read passes the check of `fsh/core/outside.py` or stays hidden from an agent. The check is Python, so its answer
-- stands here: fsh gives it before a transaction of its own ends. One without an answer (`rules` is empty), or too long for this list, is hidden.

CREATE TABLE fsh_names (name text COLLATE "C" PRIMARY KEY, rules text COLLATE "C" NOT NULL DEFAULT '', ok boolean NOT NULL DEFAULT false);
CREATE INDEX fsh_names_rules ON fsh_names (rules);
CREATE FUNCTION fsh_name(names text[]) RETURNS void LANGUAGE sql SET search_path = fsh, pg_catalog, pg_temp AS $$
    INSERT INTO fsh_names (name) SELECT DISTINCT n FROM unnest(names) n WHERE length(n) <= 120 ON CONFLICT DO NOTHING $$;
CREATE FUNCTION fsh_names_contents() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF EXISTS (SELECT 1 FROM browser_texts WHERE content_id = NEW.id) THEN PERFORM fsh_name(ARRAY[NEW.title, NEW.author_handle]); END IF; RETURN NULL; END $$;
CREATE FUNCTION fsh_names_segments() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF EXISTS (SELECT 1 FROM browser_texts WHERE content_id = NEW.content_id) THEN PERFORM fsh_name(ARRAY[NEW.author_handle, NEW.speaker_hint]); END IF; RETURN NULL; END $$;
CREATE FUNCTION fsh_names_citations() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    IF EXISTS (SELECT 1 FROM browser_texts WHERE content_id = NEW.content_id) THEN PERFORM fsh_name(ARRAY[NEW.author_handle]); END IF; RETURN NULL; END $$;
CREATE FUNCTION fsh_names_read() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ BEGIN
    PERFORM fsh_name(ARRAY(SELECT title FROM contents WHERE id = NEW.content_id UNION SELECT author_handle FROM contents WHERE id = NEW.content_id
        UNION SELECT author_handle FROM content_segments WHERE content_id = NEW.content_id UNION SELECT speaker_hint FROM content_segments WHERE content_id = NEW.content_id
        UNION SELECT author_handle FROM card_citations WHERE content_id = NEW.content_id)); RETURN NULL; END $$;
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF title, author_handle ON contents FOR EACH ROW EXECUTE FUNCTION fsh_names_contents();
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF author_handle, speaker_hint ON content_segments FOR EACH ROW EXECUTE FUNCTION fsh_names_segments();
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE OF author_handle ON card_citations FOR EACH ROW EXECUTE FUNCTION fsh_names_citations();
CREATE TRIGGER fsh_names AFTER INSERT OR UPDATE ON browser_texts FOR EACH ROW EXECUTE FUNCTION fsh_names_read();

-- --- what an agent cannot store ---------------------------------------------------------------------------------------------------------
-- It has read an empty text and would write that back (`outside.WRITES`). A connection for an agent sets `fsh.locked`.

CREATE FUNCTION fsh_shut() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE one text; BEGIN
    IF TG_TABLE_NAME = 'contents' THEN one := OLD.id; ELSIF TG_OP = 'INSERT' THEN one := NEW.content_id; ELSE one := OLD.content_id; END IF;
    IF EXISTS (SELECT 1 FROM browser_texts WHERE content_id = one) THEN RAISE EXCEPTION 'TEXT_LOCKED' USING ERRCODE = 'integrity_constraint_violation'; END IF;
    RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END; END $$;
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF title, description, url, author_handle, links_json, mentions_json, media_json, extra_json, summary, content_hash ON contents FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_d BEFORE DELETE ON contents FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF text, seq, locator_json ON content_segments FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_d BEFORE DELETE ON content_segments FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_i BEFORE INSERT ON content_segments FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_u BEFORE UPDATE ON segment_translations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_d BEFORE DELETE ON segment_translations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_i BEFORE INSERT ON segment_translations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF quote, locator_json, content_id ON card_citations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_d BEFORE DELETE ON card_citations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
CREATE TRIGGER fsh_shut_i BEFORE INSERT ON card_citations FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut();
-- What a sync makes of the empty text is not stored; the vectors of the user stay.
CREATE FUNCTION fsh_shut_vector() RETURNS trigger LANGUAGE plpgsql SET search_path = fsh, pg_catalog, pg_temp AS $$ DECLARE one embeddings := CASE TG_OP WHEN 'INSERT' THEN NEW ELSE OLD END; BEGIN
    IF one.kind = 'segment' AND EXISTS (SELECT 1 FROM browser_texts WHERE content_id = split_part(one.ref, '#', 1)) THEN RETURN NULL; END IF;
    RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END; END $$;
CREATE TRIGGER fsh_shut_i BEFORE INSERT ON embeddings FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut_vector();
CREATE TRIGGER fsh_shut_u BEFORE UPDATE OF vector, text_hash ON embeddings FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut_vector();
CREATE TRIGGER fsh_shut_d BEFORE DELETE ON embeddings FOR EACH ROW WHEN (current_setting('fsh.locked', true) = 'on') EXECUTE FUNCTION fsh_shut_vector();

-- --- what the server may note of the texts ------------------------------------------------------------------------------------------------
-- `ANALYZE` keeps samples of a column where `forget` does not reach them (they stay when a table becomes empty). So it keeps none of a text, but for those that
-- have a list of allowed words.

DO $$ DECLARE it record; BEGIN
    FOR it IN SELECT c.oid::regclass AS place, c.relkind, a.attname, a.attnum FROM pg_catalog.pg_attribute a JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
             WHERE c.relnamespace = 'fsh'::regnamespace AND a.attnum > 0 AND NOT a.attisdropped AND (
                 c.relkind = 'r' AND a.atttypid IN ('text'::regtype, 'text[]'::regtype, 'bytea'::regtype)
                     AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint r WHERE r.conrelid = c.oid AND r.contype = 'c' AND r.conkey = ARRAY[a.attnum] AND pg_catalog.pg_get_constraintdef(r.oid) LIKE '%= ANY (ARRAY[%')
                 OR c.relkind = 'i' AND EXISTS (SELECT 1 FROM pg_catalog.pg_index i WHERE i.indexrelid = c.oid AND i.indkey[a.attnum - 1] = 0)) LOOP
        EXECUTE format('ALTER %s %s ALTER COLUMN %s SET STATISTICS 0', CASE it.relkind WHEN 'r' THEN 'TABLE' ELSE 'INDEX' END, it.place, CASE it.relkind WHEN 'r' THEN quote_ident(it.attname) ELSE it.attnum::text END);
    END LOOP; END $$;

-- --- the rows of a new store, as the migrations of SQLite leave them --------------------------------------------------------------------------
INSERT INTO agent_runs (skill, goal, harness, outcome) VALUES ('migration', '019_start', 'manual', 'success');
INSERT INTO vector_log (mark) VALUES (random());
INSERT INTO forget_salt (one, salt) VALUES (1, substring(sha256(uuid_send(gen_random_uuid()) || uuid_send(gen_random_uuid())) FROM 1 FOR 16));


-- --- what `fsh kb schema` says of a column: as on SQLite, its type there, `!` when it is never empty, and its place in the key -----------------

COMMENT ON COLUMN agent_runs.id IS 'INTEGER 1';
COMMENT ON COLUMN agent_runs.skill IS 'TEXT!';
COMMENT ON COLUMN agent_runs.goal IS 'TEXT';
COMMENT ON COLUMN agent_runs.harness IS 'TEXT';
COMMENT ON COLUMN agent_runs.model IS 'TEXT';
COMMENT ON COLUMN agent_runs.parent_run_id IS 'INTEGER';
COMMENT ON COLUMN agent_runs.started_at IS 'TEXT!';
COMMENT ON COLUMN agent_runs.finished_at IS 'TEXT';
COMMENT ON COLUMN agent_runs.outcome IS 'TEXT';
COMMENT ON COLUMN agent_runs.stats_json IS 'TEXT!';
COMMENT ON COLUMN agent_runs.errors_json IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.id IS 'INTEGER 1';
COMMENT ON COLUMN agent_sessions.run_id IS 'INTEGER';
COMMENT ON COLUMN agent_sessions.kind IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.site IS 'TEXT';
COMMENT ON COLUMN agent_sessions.content_id IS 'TEXT';
COMMENT ON COLUMN agent_sessions.task IS 'TEXT';
COMMENT ON COLUMN agent_sessions.program IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.program_version IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.model IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.prompt_version IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.started_at IS 'TEXT!';
COMMENT ON COLUMN agent_sessions.finished_at IS 'TEXT';
COMMENT ON COLUMN agent_sessions.result IS 'TEXT';
COMMENT ON COLUMN agent_sessions.stopped IS 'TEXT';
COMMENT ON COLUMN agent_sessions.items IS 'INTEGER!';
COMMENT ON COLUMN agent_sessions.calls IS 'INTEGER!';
COMMENT ON COLUMN agent_sessions.refused IS 'INTEGER!';
COMMENT ON COLUMN agent_sessions.blocked IS 'INTEGER!';
COMMENT ON COLUMN browser_sessions.domain IS 'TEXT 1';
COMMENT ON COLUMN browser_sessions.platform IS 'TEXT';
COMMENT ON COLUMN browser_sessions.cookie_count IS 'INTEGER!';
COMMENT ON COLUMN browser_sessions.earliest_expiry IS 'TEXT';
COMMENT ON COLUMN browser_sessions.has_local_storage IS 'INTEGER!';
COMMENT ON COLUMN browser_sessions.bundle_id IS 'TEXT!';
COMMENT ON COLUMN browser_sessions.imported_at IS 'TEXT!';
COMMENT ON COLUMN browser_sessions.verified_at IS 'TEXT';
COMMENT ON COLUMN browser_sessions.login_state IS 'TEXT!';
COMMENT ON COLUMN browser_texts.content_id IS 'TEXT 1';
COMMENT ON COLUMN browser_texts.site IS 'TEXT!';
COMMENT ON COLUMN browser_texts.steps_version IS 'INTEGER!';
COMMENT ON COLUMN browser_texts.session IS 'INTEGER';
COMMENT ON COLUMN browser_texts.read_at IS 'TEXT!';
COMMENT ON COLUMN budget_usage.platform IS 'TEXT! 1';
COMMENT ON COLUMN budget_usage.window_kind IS 'TEXT! 2';
COMMENT ON COLUMN budget_usage.window_start IS 'TEXT! 3';
COMMENT ON COLUMN budget_usage.count IS 'INTEGER!';
COMMENT ON COLUMN card_backing.id IS 'INTEGER';
COMMENT ON COLUMN card_backing.card_id IS 'INTEGER';
COMMENT ON COLUMN card_backing.content_id IS 'TEXT';
COMMENT ON COLUMN card_backing.segment_seq IS 'INTEGER';
COMMENT ON COLUMN card_backing.locator_json IS 'TEXT';
COMMENT ON COLUMN card_backing.person_id IS 'TEXT';
COMMENT ON COLUMN card_backing.author_handle IS 'TEXT';
COMMENT ON COLUMN card_backing.speaker_role IS 'TEXT';
COMMENT ON COLUMN card_backing.attribution_confidence IS 'REAL';
COMMENT ON COLUMN card_backing.quote IS 'TEXT';
COMMENT ON COLUMN card_backing.quote_verified IS 'INTEGER';
COMMENT ON COLUMN card_backing.stance IS 'TEXT';
COMMENT ON COLUMN card_backing.run_id IS 'INTEGER';
COMMENT ON COLUMN card_backing.added_at IS 'TEXT';
COMMENT ON COLUMN card_backing.evidence_level IS 'TEXT';
COMMENT ON COLUMN card_backing.said_on IS 'TEXT';
COMMENT ON COLUMN card_backing.withdrawn_at IS 'TEXT';
COMMENT ON COLUMN card_citations.id IS 'INTEGER 1';
COMMENT ON COLUMN card_citations.card_id IS 'INTEGER!';
COMMENT ON COLUMN card_citations.content_id IS 'TEXT!';
COMMENT ON COLUMN card_citations.segment_seq IS 'INTEGER';
COMMENT ON COLUMN card_citations.locator_json IS 'TEXT!';
COMMENT ON COLUMN card_citations.person_id IS 'TEXT';
COMMENT ON COLUMN card_citations.author_handle IS 'TEXT';
COMMENT ON COLUMN card_citations.speaker_role IS 'TEXT';
COMMENT ON COLUMN card_citations.attribution_confidence IS 'REAL!';
COMMENT ON COLUMN card_citations.quote IS 'TEXT!';
COMMENT ON COLUMN card_citations.quote_verified IS 'INTEGER!';
COMMENT ON COLUMN card_citations.stance IS 'TEXT!';
COMMENT ON COLUMN card_citations.run_id IS 'INTEGER';
COMMENT ON COLUMN card_citations.added_at IS 'TEXT!';
COMMENT ON COLUMN card_citations.evidence_level IS 'TEXT!';
COMMENT ON COLUMN card_citations.said_on IS 'TEXT!';
COMMENT ON COLUMN card_citations.withdrawn_at IS 'TEXT';
COMMENT ON COLUMN card_history.id IS 'INTEGER 1';
COMMENT ON COLUMN card_history.card_id IS 'INTEGER!';
COMMENT ON COLUMN card_history.snapshot_json IS 'TEXT!';
COMMENT ON COLUMN card_history.reason IS 'TEXT!';
COMMENT ON COLUMN card_history.run_id IS 'INTEGER';
COMMENT ON COLUMN card_history.at IS 'TEXT!';
COMMENT ON COLUMN card_links.from_card IS 'INTEGER! 1';
COMMENT ON COLUMN card_links.to_card IS 'INTEGER! 2';
COMMENT ON COLUMN card_links.relation IS 'TEXT! 3';
COMMENT ON COLUMN card_links.rationale IS 'TEXT';
COMMENT ON COLUMN card_links.run_id IS 'INTEGER';
COMMENT ON COLUMN card_links.created_at IS 'TEXT!';
COMMENT ON COLUMN card_stats.card_id IS 'INTEGER';
COMMENT ON COLUMN card_stats.citations IS '';
COMMENT ON COLUMN card_stats.persons IS '';
COMMENT ON COLUMN card_stats.contents IS '';
COMMENT ON COLUMN card_stats.contradictions IS '';
COMMENT ON COLUMN card_suspensions.id IS 'INTEGER 1';
COMMENT ON COLUMN card_suspensions.card_id IS 'INTEGER!';
COMMENT ON COLUMN card_suspensions.why IS 'TEXT!';
COMMENT ON COLUMN card_suspensions.suspended_at IS 'TEXT!';
COMMENT ON COLUMN card_suspensions.ended_at IS 'TEXT';
COMMENT ON COLUMN common_words.word IS 'TEXT! 1';
COMMENT ON COLUMN common_words.segments IS 'INTEGER!';
COMMENT ON COLUMN common_words.upto_id IS 'INTEGER!';
COMMENT ON COLUMN common_words.counted_at IS 'TEXT!';
COMMENT ON COLUMN content_segments.id IS 'INTEGER 1';
COMMENT ON COLUMN content_segments.content_id IS 'TEXT!';
COMMENT ON COLUMN content_segments.seq IS 'INTEGER!';
COMMENT ON COLUMN content_segments.kind IS 'TEXT!';
COMMENT ON COLUMN content_segments.locator_json IS 'TEXT!';
COMMENT ON COLUMN content_segments.author_handle IS 'TEXT';
COMMENT ON COLUMN content_segments.person_id IS 'TEXT';
COMMENT ON COLUMN content_segments.speaker_hint IS 'TEXT';
COMMENT ON COLUMN content_segments.text IS 'TEXT!';
COMMENT ON COLUMN contents.id IS 'TEXT 1';
COMMENT ON COLUMN contents.source_id IS 'TEXT';
COMMENT ON COLUMN contents.platform IS 'TEXT!';
COMMENT ON COLUMN contents.content_type IS 'TEXT!';
COMMENT ON COLUMN contents.url IS 'TEXT';
COMMENT ON COLUMN contents.title IS 'TEXT';
COMMENT ON COLUMN contents.description IS 'TEXT';
COMMENT ON COLUMN contents.author_handle IS 'TEXT';
COMMENT ON COLUMN contents.author_platform_user_id IS 'TEXT';
COMMENT ON COLUMN contents.person_id IS 'TEXT';
COMMENT ON COLUMN contents.published_at IS 'TEXT';
COMMENT ON COLUMN contents.language IS 'TEXT';
COMMENT ON COLUMN contents.duration_sec IS 'INTEGER';
COMMENT ON COLUMN contents.metrics_json IS 'TEXT!';
COMMENT ON COLUMN contents.links_json IS 'TEXT!';
COMMENT ON COLUMN contents.mentions_json IS 'TEXT!';
COMMENT ON COLUMN contents.media_json IS 'TEXT!';
COMMENT ON COLUMN contents.extra_json IS 'TEXT!';
COMMENT ON COLUMN contents.parent_content_id IS 'TEXT';
COMMENT ON COLUMN contents.raw_path IS 'TEXT';
COMMENT ON COLUMN contents.fetch_method IS 'TEXT';
COMMENT ON COLUMN contents.fetched_at IS 'TEXT';
COMMENT ON COLUMN contents.content_hash IS 'TEXT';
COMMENT ON COLUMN contents.duplicate_of IS 'TEXT';
COMMENT ON COLUMN contents.process_status IS 'TEXT!';
COMMENT ON COLUMN contents.processed_upto_seq IS 'INTEGER!';
COMMENT ON COLUMN contents.cards_count IS 'INTEGER!';
COMMENT ON COLUMN contents.processed_with IS 'TEXT';
COMMENT ON COLUMN contents.processed_at IS 'TEXT';
COMMENT ON COLUMN contents.process_error IS 'TEXT';
COMMENT ON COLUMN contents.summary IS 'TEXT';
COMMENT ON COLUMN contents.created_at IS 'TEXT!';
COMMENT ON COLUMN contents.updated_at IS 'TEXT!';
COMMENT ON COLUMN contradiction_moves.id IS 'INTEGER 1';
COMMENT ON COLUMN contradiction_moves.contradiction_id IS 'INTEGER!';
COMMENT ON COLUMN contradiction_moves.state IS 'TEXT!';
COMMENT ON COLUMN contradiction_moves.by IS 'TEXT!';
COMMENT ON COLUMN contradiction_moves.reason IS 'TEXT!';
COMMENT ON COLUMN contradiction_moves.when_a IS 'TEXT';
COMMENT ON COLUMN contradiction_moves.when_b IS 'TEXT';
COMMENT ON COLUMN contradiction_moves.added IS 'INTEGER!';
COMMENT ON COLUMN contradiction_moves.gap_id IS 'INTEGER';
COMMENT ON COLUMN contradiction_moves.run_id IS 'INTEGER';
COMMENT ON COLUMN contradiction_moves.at IS 'TEXT!';
COMMENT ON COLUMN contradictions.id IS 'INTEGER 1';
COMMENT ON COLUMN contradictions.card_a IS 'INTEGER!';
COMMENT ON COLUMN contradictions.card_b IS 'INTEGER!';
COMMENT ON COLUMN dedup_decisions.id IS 'INTEGER 1';
COMMENT ON COLUMN dedup_decisions.fingerprint IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.new_card_json IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.candidate_ids_json IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.decision IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.target_card IS 'INTEGER';
COMMENT ON COLUMN dedup_decisions.result_card IS 'INTEGER!';
COMMENT ON COLUMN dedup_decisions.rationale IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.produced_by IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.run_id IS 'INTEGER';
COMMENT ON COLUMN dedup_decisions.reviewed IS 'TEXT';
COMMENT ON COLUMN dedup_decisions.review_note IS 'TEXT';
COMMENT ON COLUMN dedup_decisions.created_at IS 'TEXT!';
COMMENT ON COLUMN dedup_decisions.transformer_version IS 'TEXT';
COMMENT ON COLUMN embeddings.kind IS 'TEXT! 1';
COMMENT ON COLUMN embeddings.ref IS 'TEXT! 2';
COMMENT ON COLUMN embeddings.model IS 'TEXT! 3';
COMMENT ON COLUMN embeddings.dim IS 'INTEGER!';
COMMENT ON COLUMN embeddings.text_hash IS 'TEXT!';
COMMENT ON COLUMN embeddings.vector IS 'BLOB!';
COMMENT ON COLUMN embeddings.created_at IS 'TEXT!';
COMMENT ON COLUMN embeddings.seq IS 'INTEGER!';
COMMENT ON COLUMN explore_queue.id IS 'INTEGER 1';
COMMENT ON COLUMN explore_queue.target IS 'TEXT!';
COMMENT ON COLUMN explore_queue.target_kind IS 'TEXT!';
COMMENT ON COLUMN explore_queue.platform IS 'TEXT!';
COMMENT ON COLUMN explore_queue.action IS 'TEXT!';
COMMENT ON COLUMN explore_queue.origin IS 'TEXT!';
COMMENT ON COLUMN explore_queue.origin_ref IS 'TEXT';
COMMENT ON COLUMN explore_queue.reason IS 'TEXT';
COMMENT ON COLUMN explore_queue.priority IS 'REAL!';
COMMENT ON COLUMN explore_queue.status IS 'TEXT!';
COMMENT ON COLUMN explore_queue.attempts IS 'INTEGER!';
COMMENT ON COLUMN explore_queue.not_before IS 'TEXT';
COMMENT ON COLUMN explore_queue.last_error IS 'TEXT';
COMMENT ON COLUMN explore_queue.run_id IS 'INTEGER';
COMMENT ON COLUMN explore_queue.created_at IS 'TEXT!';
COMMENT ON COLUMN explore_queue.updated_at IS 'TEXT!';
COMMENT ON COLUMN feedback.id IS 'INTEGER 1';
COMMENT ON COLUMN feedback.target_type IS 'TEXT!';
COMMENT ON COLUMN feedback.target_id IS 'TEXT!';
COMMENT ON COLUMN feedback.rating IS 'INTEGER!';
COMMENT ON COLUMN feedback.comment IS 'TEXT';
COMMENT ON COLUMN feedback.status IS 'TEXT!';
COMMENT ON COLUMN feedback.created_at IS 'TEXT!';
COMMENT ON COLUMN forget_salt.one IS 'INTEGER 1';
COMMENT ON COLUMN forget_salt.salt IS 'BLOB!';
COMMENT ON COLUMN forget_work.mark IS 'TEXT! 1';
COMMENT ON COLUMN forget_work.work_json IS 'TEXT!';
COMMENT ON COLUMN forgotten.mark IS 'TEXT! 1';
COMMENT ON COLUMN forgotten.kind IS 'TEXT!';
COMMENT ON COLUMN forgotten.done IS 'INTEGER!';
COMMENT ON COLUMN forgotten.at IS 'TEXT!';
COMMENT ON COLUMN history_entries.url IS 'TEXT 1';
COMMENT ON COLUMN history_entries.title IS 'TEXT';
COMMENT ON COLUMN history_entries.visit_count IS 'INTEGER';
COMMENT ON COLUMN history_entries.last_visit_at IS 'TEXT';
COMMENT ON COLUMN history_entries.bundle_id IS 'TEXT';
COMMENT ON COLUMN history_entries.triage IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.id IS 'INTEGER 1';
COMMENT ON COLUMN knowledge_cards.card_version IS 'INTEGER!';
COMMENT ON COLUMN knowledge_cards.kind IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.domain IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.category IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.subject IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.claim IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.conditions_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.action IS 'TEXT';
COMMENT ON COLUMN knowledge_cards.horizon IS 'TEXT';
COMMENT ON COLUMN knowledge_cards.instruments_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.regime_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.terms_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.aliases_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.entities_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.numbers_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.evidence_level IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.invalidation IS 'TEXT';
COMMENT ON COLUMN knowledge_cards.notes IS 'TEXT';
COMMENT ON COLUMN knowledge_cards.status IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.merged_into IS 'INTEGER';
COMMENT ON COLUMN knowledge_cards.transformer_version IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.produced_by IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.run_id IS 'INTEGER';
COMMENT ON COLUMN knowledge_cards.created_at IS 'TEXT!';
COMMENT ON COLUMN knowledge_cards.updated_at IS 'TEXT!';
COMMENT ON COLUMN knowledge_gaps.id IS 'INTEGER 1';
COMMENT ON COLUMN knowledge_gaps.query IS 'TEXT!';
COMMENT ON COLUMN knowledge_gaps.query_card_json IS 'TEXT';
COMMENT ON COLUMN knowledge_gaps.verdict IS 'TEXT!';
COMMENT ON COLUMN knowledge_gaps.status IS 'TEXT!';
COMMENT ON COLUMN knowledge_gaps.filled_by_cards_json IS 'TEXT!';
COMMENT ON COLUMN knowledge_gaps.asked_count IS 'INTEGER!';
COMMENT ON COLUMN knowledge_gaps.run_id IS 'INTEGER';
COMMENT ON COLUMN knowledge_gaps.created_at IS 'TEXT!';
COMMENT ON COLUMN knowledge_gaps.updated_at IS 'TEXT!';
COMMENT ON COLUMN leases.kind IS 'TEXT! 1';
COMMENT ON COLUMN leases.ref IS 'TEXT! 2';
COMMENT ON COLUMN leases.number IS 'INTEGER!';
COMMENT ON COLUMN leases.hand_outs IS 'INTEGER!';
COMMENT ON COLUMN leases.run_id IS 'INTEGER';
COMMENT ON COLUMN leases.ends_at IS 'TEXT!';
COMMENT ON COLUMN leases.result IS 'TEXT';
COMMENT ON COLUMN leases.answer_json IS 'TEXT';
COMMENT ON COLUMN legacy_contents.id IS 'TEXT 1';
COMMENT ON COLUMN legacy_contents.user_id IS 'TEXT!';
COMMENT ON COLUMN legacy_contents.platform IS 'TEXT!';
COMMENT ON COLUMN legacy_contents.title IS 'TEXT!';
COMMENT ON COLUMN legacy_contents.url IS 'TEXT!';
COMMENT ON COLUMN legacy_contents.content_type IS 'TEXT';
COMMENT ON COLUMN legacy_contents.duration IS 'INTEGER';
COMMENT ON COLUMN legacy_contents.published_date IS 'TEXT';
COMMENT ON COLUMN legacy_contents.view_count IS 'INTEGER';
COMMENT ON COLUMN legacy_contents.description IS 'TEXT';
COMMENT ON COLUMN legacy_contents.transcript_path IS 'TEXT';
COMMENT ON COLUMN legacy_contents.raw_text IS 'TEXT';
COMMENT ON COLUMN legacy_contents.summary IS 'TEXT';
COMMENT ON COLUMN legacy_contents.created_at IS 'TIMESTAMP';
COMMENT ON COLUMN legacy_hypotheses.id IS 'INTEGER 1';
COMMENT ON COLUMN legacy_hypotheses.content_id IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.user_id IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.title IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.category IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.direction IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.instrument IS 'TEXT';
COMMENT ON COLUMN legacy_hypotheses.hypothesis_statement IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.setup_conditions IS 'TEXT';
COMMENT ON COLUMN legacy_hypotheses.holding_period IS 'TEXT';
COMMENT ON COLUMN legacy_hypotheses.statistical_claim IS 'TEXT';
COMMENT ON COLUMN legacy_hypotheses.invalidation_risk IS 'TEXT';
COMMENT ON COLUMN legacy_hypotheses.timestamp_start IS 'REAL';
COMMENT ON COLUMN legacy_hypotheses.timestamp_end IS 'REAL';
COMMENT ON COLUMN legacy_hypotheses.timestamp_formatted IS 'TEXT';
COMMENT ON COLUMN legacy_hypotheses.verbatim_quote IS 'TEXT!';
COMMENT ON COLUMN legacy_hypotheses.created_at IS 'TIMESTAMP';
COMMENT ON COLUMN legacy_id_map.kind IS 'TEXT! 1';
COMMENT ON COLUMN legacy_id_map.old_id IS 'TEXT! 2';
COMMENT ON COLUMN legacy_id_map.new_id IS 'TEXT';
COMMENT ON COLUMN legacy_skills.id IS 'INTEGER 1';
COMMENT ON COLUMN legacy_skills.skill_name IS 'TEXT!';
COMMENT ON COLUMN legacy_skills.user_id IS 'TEXT!';
COMMENT ON COLUMN legacy_skills.platform IS 'TEXT!';
COMMENT ON COLUMN legacy_skills.skill_dir IS 'TEXT!';
COMMENT ON COLUMN legacy_skills.description IS 'TEXT';
COMMENT ON COLUMN legacy_skills.hypotheses_count IS 'INTEGER';
COMMENT ON COLUMN legacy_skills.created_at IS 'TIMESTAMP';
COMMENT ON COLUMN legacy_skills.skill_type IS 'TEXT';
COMMENT ON COLUMN legacy_skills.version IS 'TEXT';
COMMENT ON COLUMN legacy_skills.author IS 'TEXT';
COMMENT ON COLUMN legacy_users.id IS 'TEXT 1';
COMMENT ON COLUMN legacy_users.name IS 'TEXT!';
COMMENT ON COLUMN legacy_users.handle IS 'TEXT';
COMMENT ON COLUMN legacy_users.platform IS 'TEXT!';
COMMENT ON COLUMN legacy_users.profile_url IS 'TEXT';
COMMENT ON COLUMN legacy_users.topics IS 'TEXT';
COMMENT ON COLUMN legacy_users.created_at IS 'TIMESTAMP';
COMMENT ON COLUMN legacy_users.updated_at IS 'TIMESTAMP';
COMMENT ON COLUMN lessons.id IS 'INTEGER 1';
COMMENT ON COLUMN lessons.run_id IS 'INTEGER';
COMMENT ON COLUMN lessons.skill IS 'TEXT!';
COMMENT ON COLUMN lessons.kind IS 'TEXT!';
COMMENT ON COLUMN lessons.observation IS 'TEXT!';
COMMENT ON COLUMN lessons.evidence IS 'TEXT';
COMMENT ON COLUMN lessons.proposal IS 'TEXT';
COMMENT ON COLUMN lessons.status IS 'TEXT!';
COMMENT ON COLUMN lessons.ref IS 'TEXT';
COMMENT ON COLUMN lessons.created_at IS 'TEXT!';
COMMENT ON COLUMN lessons.updated_at IS 'TEXT!';
COMMENT ON COLUMN mention_keys.key IS 'TEXT! 1';
COMMENT ON COLUMN mention_keys.mention_id IS 'INTEGER! 2';
COMMENT ON COLUMN mentions.id IS 'INTEGER 1';
COMMENT ON COLUMN mentions.content_id IS 'TEXT!';
COMMENT ON COLUMN mentions.subject IS 'TEXT!';
COMMENT ON COLUMN mentions.role IS 'TEXT!';
COMMENT ON COLUMN mentions.said_json IS 'TEXT!';
COMMENT ON COLUMN mentions.status IS 'TEXT!';
COMMENT ON COLUMN mentions.person_id IS 'TEXT';
COMMENT ON COLUMN mentions.proof IS 'TEXT';
COMMENT ON COLUMN mentions.run_id IS 'INTEGER';
COMMENT ON COLUMN mentions.created_at IS 'TEXT!';
COMMENT ON COLUMN name_words.word IS 'TEXT! 1';
COMMENT ON COLUMN name_words.person_id IS 'TEXT! 2';
COMMENT ON COLUMN name_words.name IS 'TEXT! 3';
COMMENT ON COLUMN page_accounts.key IS 'TEXT! 1';
COMMENT ON COLUMN page_accounts.content_id IS 'TEXT! 2';
COMMENT ON COLUMN person_aliases.alias_key IS 'TEXT! 1';
COMMENT ON COLUMN person_aliases.alias IS 'TEXT!';
COMMENT ON COLUMN person_aliases.platform IS 'TEXT! 2';
COMMENT ON COLUMN person_aliases.person_id IS 'TEXT!';
COMMENT ON COLUMN person_appearances.id IS 'INTEGER 1';
COMMENT ON COLUMN person_appearances.person_id IS 'TEXT!';
COMMENT ON COLUMN person_appearances.content_id IS 'TEXT';
COMMENT ON COLUMN person_appearances.source_id IS 'TEXT';
COMMENT ON COLUMN person_appearances.role IS 'TEXT!';
COMMENT ON COLUMN person_appearances.match_confidence IS 'REAL!';
COMMENT ON COLUMN person_appearances.match_status IS 'TEXT!';
COMMENT ON COLUMN person_appearances.evidence IS 'TEXT';
COMMENT ON COLUMN person_appearances.run_id IS 'INTEGER';
COMMENT ON COLUMN person_appearances.created_at IS 'TEXT!';
COMMENT ON COLUMN person_calls.call IS 'TEXT! 1';
COMMENT ON COLUMN person_calls.person_id IS 'TEXT!';
COMMENT ON COLUMN person_decisions.id IS 'INTEGER 1';
COMMENT ON COLUMN person_decisions.review_id IS 'INTEGER!';
COMMENT ON COLUMN person_decisions.answer IS 'TEXT!';
COMMENT ON COLUMN person_decisions.person_id IS 'TEXT';
COMMENT ON COLUMN person_decisions.reason IS 'TEXT!';
COMMENT ON COLUMN person_decisions.quote IS 'TEXT!';
COMMENT ON COLUMN person_decisions.by IS 'TEXT!';
COMMENT ON COLUMN person_decisions.run_id IS 'INTEGER';
COMMENT ON COLUMN person_decisions.created_at IS 'TEXT!';
COMMENT ON COLUMN person_decisions.removed_at IS 'TEXT';
COMMENT ON COLUMN person_decisions.proposed IS 'TEXT';
COMMENT ON COLUMN person_decisions.ground IS 'TEXT';
COMMENT ON COLUMN person_decisions.seconds IS 'INTEGER';
COMMENT ON COLUMN person_images.id IS 'INTEGER 1';
COMMENT ON COLUMN person_images.person_id IS 'TEXT!';
COMMENT ON COLUMN person_images.kind IS 'TEXT!';
COMMENT ON COLUMN person_images.platform IS 'TEXT';
COMMENT ON COLUMN person_images.source_url IS 'TEXT!';
COMMENT ON COLUMN person_images.path IS 'TEXT!';
COMMENT ON COLUMN person_images.sha256 IS 'TEXT!';
COMMENT ON COLUMN person_images.mime IS 'TEXT';
COMMENT ON COLUMN person_images.width IS 'INTEGER';
COMMENT ON COLUMN person_images.height IS 'INTEGER';
COMMENT ON COLUMN person_images.bytes IS 'INTEGER';
COMMENT ON COLUMN person_images.fetched_at IS 'TEXT!';
COMMENT ON COLUMN person_images.run_id IS 'INTEGER';
COMMENT ON COLUMN person_links.id IS 'INTEGER 1';
COMMENT ON COLUMN person_links.person_id IS 'TEXT!';
COMMENT ON COLUMN person_links.url IS 'TEXT!';
COMMENT ON COLUMN person_links.kind IS 'TEXT!';
COMMENT ON COLUMN person_links.platform IS 'TEXT!';
COMMENT ON COLUMN person_links.handle IS 'TEXT';
COMMENT ON COLUMN person_links.label IS 'TEXT';
COMMENT ON COLUMN person_links.confidence IS 'REAL!';
COMMENT ON COLUMN person_links.match_status IS 'TEXT!';
COMMENT ON COLUMN person_links.evidence IS 'TEXT';
COMMENT ON COLUMN person_links.source_id IS 'TEXT';
COMMENT ON COLUMN person_links.run_id IS 'INTEGER';
COMMENT ON COLUMN person_links.created_at IS 'TEXT!';
COMMENT ON COLUMN person_links.updated_at IS 'TEXT!';
COMMENT ON COLUMN person_merge_rows.merge_id IS 'INTEGER! 1';
COMMENT ON COLUMN person_merge_rows.tab IS 'TEXT! 2';
COMMENT ON COLUMN person_merge_rows.key IS 'TEXT! 3';
COMMENT ON COLUMN person_merge_rows.back IS 'INTEGER!';
COMMENT ON COLUMN person_merges.id IS 'INTEGER 1';
COMMENT ON COLUMN person_merges.src IS 'TEXT!';
COMMENT ON COLUMN person_merges.dst IS 'TEXT!';
COMMENT ON COLUMN person_merges.by IS 'TEXT!';
COMMENT ON COLUMN person_merges.why IS 'TEXT!';
COMMENT ON COLUMN person_merges.src_updated_at IS 'TEXT!';
COMMENT ON COLUMN person_merges.last_decision IS 'INTEGER!';
COMMENT ON COLUMN person_merges.run_id IS 'INTEGER';
COMMENT ON COLUMN person_merges.created_at IS 'TEXT!';
COMMENT ON COLUMN person_merges.undone_at IS 'TEXT';
COMMENT ON COLUMN person_merges.undone_by IS 'TEXT';
COMMENT ON COLUMN person_names.person_id IS 'TEXT! 1';
COMMENT ON COLUMN person_names.name IS 'TEXT! 2';
COMMENT ON COLUMN person_review_keys.key IS 'TEXT! 1';
COMMENT ON COLUMN person_review_keys.review_id IS 'INTEGER! 2';
COMMENT ON COLUMN person_reviews.id IS 'INTEGER 1';
COMMENT ON COLUMN person_reviews.kind IS 'TEXT!';
COMMENT ON COLUMN person_reviews.subject IS 'TEXT!';
COMMENT ON COLUMN person_reviews.source IS 'TEXT';
COMMENT ON COLUMN person_reviews.said_json IS 'TEXT!';
COMMENT ON COLUMN person_reviews.candidates_json IS 'TEXT!';
COMMENT ON COLUMN person_reviews.why IS 'TEXT';
COMMENT ON COLUMN person_reviews.points IS 'INTEGER!';
COMMENT ON COLUMN person_reviews.status IS 'TEXT!';
COMMENT ON COLUMN person_reviews.run_id IS 'INTEGER';
COMMENT ON COLUMN person_reviews.created_at IS 'TEXT!';
COMMENT ON COLUMN person_skills.id IS 'INTEGER 1';
COMMENT ON COLUMN person_skills.person_id IS 'TEXT!';
COMMENT ON COLUMN person_skills.skill_name IS 'TEXT!';
COMMENT ON COLUMN person_skills.category IS 'TEXT!';
COMMENT ON COLUMN person_skills.title IS 'TEXT!';
COMMENT ON COLUMN person_skills.summary IS 'TEXT';
COMMENT ON COLUMN person_skills.content_markdown IS 'TEXT!';
COMMENT ON COLUMN person_skills.rules_json IS 'TEXT!';
COMMENT ON COLUMN person_skills.source_card_ids_json IS 'TEXT!';
COMMENT ON COLUMN person_skills.produced_by IS 'TEXT!';
COMMENT ON COLUMN person_skills.run_id IS 'INTEGER';
COMMENT ON COLUMN person_skills.updated_at IS 'TEXT!';
COMMENT ON COLUMN person_stats.person_id IS 'TEXT';
COMMENT ON COLUMN person_stats.cards IS '';
COMMENT ON COLUMN person_stats.appearances IS '';
COMMENT ON COLUMN person_stats.sources IS '';
COMMENT ON COLUMN persons.id IS 'TEXT 1';
COMMENT ON COLUMN persons.canonical_name IS 'TEXT!';
COMMENT ON COLUMN persons.moniker IS 'TEXT';
COMMENT ON COLUMN persons.bio IS 'TEXT';
COMMENT ON COLUMN persons.avatar_url IS 'TEXT';
COMMENT ON COLUMN persons.trading_style IS 'TEXT';
COMMENT ON COLUMN persons.primary_markets IS 'TEXT';
COMMENT ON COLUMN persons.verified_records IS 'TEXT';
COMMENT ON COLUMN persons.visibility IS 'TEXT!';
COMMENT ON COLUMN persons.status IS 'TEXT!';
COMMENT ON COLUMN persons.merged_into IS 'TEXT';
COMMENT ON COLUMN persons.created_at IS 'TEXT!';
COMMENT ON COLUMN persons.updated_at IS 'TEXT!';
COMMENT ON COLUMN persons.avatar_path IS 'TEXT';
COMMENT ON COLUMN persons.avatar_sha256 IS 'TEXT';
COMMENT ON COLUMN persons.avatar_mime IS 'TEXT';
COMMENT ON COLUMN persons.avatar_fetched_at IS 'TEXT';
COMMENT ON COLUMN persons.profession IS 'TEXT';
COMMENT ON COLUMN persons.affiliation IS 'TEXT';
COMMENT ON COLUMN persons.domains IS 'TEXT';
COMMENT ON COLUMN persons.homepage IS 'TEXT';
COMMENT ON COLUMN persons.relevance IS 'TEXT';
COMMENT ON COLUMN persons.external_ids IS 'TEXT!';
COMMENT ON COLUMN quote_now.citation_id IS 'INTEGER';
COMMENT ON COLUMN quote_now.card_id IS 'INTEGER';
COMMENT ON COLUMN quote_now.content_id IS 'TEXT';
COMMENT ON COLUMN quote_now.said_on IS 'TEXT';
COMMENT ON COLUMN quote_now.person_id IS '';
COMMENT ON COLUMN quote_now.stance IS 'TEXT';
COMMENT ON COLUMN quote_now.evidence_level IS 'TEXT';
COMMENT ON COLUMN quote_now.kind IS 'TEXT';
COMMENT ON COLUMN quote_now.live IS '';
COMMENT ON COLUMN quote_states.id IS 'INTEGER 1';
COMMENT ON COLUMN quote_states.citation_id IS 'INTEGER!';
COMMENT ON COLUMN quote_states.at IS 'TEXT!';
COMMENT ON COLUMN quote_states.said_on IS 'TEXT!';
COMMENT ON COLUMN quote_states.person_id IS 'TEXT';
COMMENT ON COLUMN quote_states.stance IS 'TEXT!';
COMMENT ON COLUMN quote_states.evidence_level IS 'TEXT!';
COMMENT ON COLUMN quote_states.kind IS 'TEXT!';
COMMENT ON COLUMN quote_states.live IS 'INTEGER!';
COMMENT ON COLUMN schema_migrations.version IS 'INTEGER 1';
COMMENT ON COLUMN schema_migrations.name IS 'TEXT!';
COMMENT ON COLUMN schema_migrations.applied_at IS 'TIMESTAMP';
COMMENT ON COLUMN seen_items.key IS 'TEXT 1';
COMMENT ON COLUMN seen_items.platform IS 'TEXT!';
COMMENT ON COLUMN seen_items.kind IS 'TEXT';
COMMENT ON COLUMN seen_items.url IS 'TEXT';
COMMENT ON COLUMN seen_items.title IS 'TEXT';
COMMENT ON COLUMN seen_items.source_id IS 'TEXT';
COMMENT ON COLUMN seen_items.status IS 'TEXT!';
COMMENT ON COLUMN seen_items.note IS 'TEXT';
COMMENT ON COLUMN seen_items.times_seen IS 'INTEGER!';
COMMENT ON COLUMN seen_items.first_seen IS 'TEXT!';
COMMENT ON COLUMN seen_items.last_seen IS 'TEXT!';
COMMENT ON COLUMN seen_items.run_id IS 'INTEGER';
COMMENT ON COLUMN segment_translations.content_id IS 'TEXT! 1';
COMMENT ON COLUMN segment_translations.seq IS 'INTEGER! 2';
COMMENT ON COLUMN segment_translations.source_lang IS 'TEXT';
COMMENT ON COLUMN segment_translations.text_en IS 'TEXT!';
COMMENT ON COLUMN segment_translations.run_id IS 'INTEGER';
COMMENT ON COLUMN segment_translations.created_at IS 'TEXT!';
COMMENT ON COLUMN sources.id IS 'TEXT 1';
COMMENT ON COLUMN sources.platform IS 'TEXT!';
COMMENT ON COLUMN sources.kind IS 'TEXT!';
COMMENT ON COLUMN sources.url IS 'TEXT';
COMMENT ON COLUMN sources.title IS 'TEXT';
COMMENT ON COLUMN sources.person_id IS 'TEXT';
COMMENT ON COLUMN sources.requires_session IS 'INTEGER!';
COMMENT ON COLUMN sources.crawl_cursor IS 'TEXT';
COMMENT ON COLUMN sources.last_crawled_at IS 'TEXT';
COMMENT ON COLUMN sources.status IS 'TEXT!';
COMMENT ON COLUMN sources.notes IS 'TEXT';
COMMENT ON COLUMN sources.created_at IS 'TEXT!';
COMMENT ON COLUMN sources.avatar_url IS 'TEXT';
COMMENT ON COLUMN sources.avatar_path IS 'TEXT';
COMMENT ON COLUMN sources.avatar_sha256 IS 'TEXT';
COMMENT ON COLUMN vector_log.seq IS 'INTEGER 1';
COMMENT ON COLUMN vector_log.mark IS 'INTEGER!';
COMMENT ON COLUMN vector_log.kind IS 'TEXT';
COMMENT ON COLUMN vector_log.ref IS 'TEXT';
COMMENT ON COLUMN vector_log.model IS 'TEXT';
COMMENT ON COLUMN vocabulary.term IS 'TEXT 1';
COMMENT ON COLUMN vocabulary.label IS 'TEXT!';
COMMENT ON COLUMN vocabulary.facet IS 'TEXT!';
COMMENT ON COLUMN vocabulary.aliases_json IS 'TEXT!';
COMMENT ON COLUMN vocabulary.broader IS 'TEXT';
COMMENT ON COLUMN vocabulary.definition IS 'TEXT';
COMMENT ON COLUMN vocabulary.status IS 'TEXT!';
COMMENT ON COLUMN vocabulary.merged_into IS 'TEXT';
COMMENT ON COLUMN vocabulary.run_id IS 'INTEGER';
COMMENT ON COLUMN vocabulary.created_at IS 'TEXT!';