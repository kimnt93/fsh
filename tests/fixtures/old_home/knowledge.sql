-- A small database with invented data, written by the code of commit c934c67 (`finsocnet kb ...`) and dumped as SQL.
BEGIN;
CREATE TABLE schema_migrations (
               version INTEGER PRIMARY KEY,
               name TEXT NOT NULL,
               applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE "legacy_users" (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    handle TEXT,
    platform TEXT NOT NULL DEFAULT 'youtube', -- youtube, x, reddit, medium, annas_archive, arxiv, podcast, web
    profile_url TEXT,
    topics TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE "legacy_contents" (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'youtube',
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    content_type TEXT DEFAULT 'video', -- video, short, stream, post, thread, article, book, paper
    duration INTEGER DEFAULT 0,
    published_date TEXT,
    view_count INTEGER DEFAULT 0,
    description TEXT,
    transcript_path TEXT,
    raw_text TEXT,
    summary TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(user_id) REFERENCES "legacy_users"(id) ON DELETE CASCADE
);
CREATE TABLE "legacy_hypotheses" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL, -- holding_period, stock_selection, execution, risk_management, edge
    direction TEXT NOT NULL, -- LONG, SHORT, NEUTRAL, BOTH
    instrument TEXT DEFAULT 'equities',
    hypothesis_statement TEXT NOT NULL,
    setup_conditions TEXT,
    holding_period TEXT,
    statistical_claim TEXT,
    invalidation_risk TEXT,
    timestamp_start REAL DEFAULT 0.0,
    timestamp_end REAL DEFAULT 0.0,
    timestamp_formatted TEXT,
    verbatim_quote TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(content_id) REFERENCES "legacy_contents"(id) ON DELETE CASCADE,
    FOREIGN KEY(user_id) REFERENCES "legacy_users"(id) ON DELETE CASCADE
);
CREATE TABLE "legacy_skills" (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill_name TEXT UNIQUE NOT NULL,
    user_id TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'youtube',
    skill_dir TEXT NOT NULL,
    description TEXT,
    hypotheses_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, skill_type TEXT DEFAULT 'improved', version TEXT DEFAULT '1.0.0', author TEXT DEFAULT 'finsocnet',
    FOREIGN KEY(user_id) REFERENCES "legacy_users"(id) ON DELETE CASCADE
);
CREATE TABLE agent_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    skill         TEXT NOT NULL,
    goal          TEXT,
    harness       TEXT,
    model         TEXT,
    parent_run_id INTEGER REFERENCES agent_runs(id),
    started_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    finished_at   TEXT,
    outcome       TEXT CHECK (outcome IN ('success','partial','failed','aborted')),
    stats_json    TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(stats_json)),
    errors_json   TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(errors_json))
);
CREATE TABLE sources (
    id               TEXT PRIMARY KEY,
    platform         TEXT NOT NULL,
    kind             TEXT NOT NULL,
    url              TEXT,
    title            TEXT,
    person_id        TEXT REFERENCES persons(id),
    requires_session INTEGER NOT NULL DEFAULT 0,
    crawl_cursor     TEXT,
    last_crawled_at  TEXT,
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','blocked','gone','needs_review')),
    notes            TEXT,
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
, avatar_url TEXT, avatar_path TEXT, avatar_sha256 TEXT);
CREATE TABLE contents (
    id                 TEXT PRIMARY KEY,
    source_id          TEXT REFERENCES sources(id),
    platform           TEXT NOT NULL,
    content_type       TEXT NOT NULL,
    url                TEXT,
    title              TEXT,
    description        TEXT,
    author_handle      TEXT,
    author_platform_user_id TEXT,
    person_id          TEXT REFERENCES persons(id),
    published_at       TEXT,
    language           TEXT,
    duration_sec       INTEGER,
    metrics_json       TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metrics_json)),
    links_json         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(links_json)),
    mentions_json      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(mentions_json)),
    media_json         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(media_json)),
    extra_json         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(extra_json)),
    parent_content_id  TEXT REFERENCES contents(id),
    raw_path           TEXT,
    fetch_method       TEXT,
    fetched_at         TEXT,
    content_hash       TEXT,
    duplicate_of       TEXT REFERENCES contents(id),
    process_status     TEXT NOT NULL DEFAULT 'new' CHECK (process_status IN
                       ('metadata_only','new','processing','processed','failed','skipped_duplicate','needs_review')),
    processed_upto_seq INTEGER NOT NULL DEFAULT -1,
    cards_count        INTEGER NOT NULL DEFAULT 0,
    processed_with     TEXT,
    processed_at       TEXT,
    process_error      TEXT,
    summary            TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE content_segments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id     TEXT NOT NULL REFERENCES contents(id),
    seq            INTEGER NOT NULL,
    kind           TEXT NOT NULL,
    locator_json   TEXT NOT NULL CHECK (json_valid(locator_json)),
    author_handle  TEXT,
    person_id      TEXT REFERENCES persons(id),
    speaker_hint   TEXT,
    text           TEXT NOT NULL,
    UNIQUE (content_id, seq)
);
CREATE VIRTUAL TABLE segments_fts USING fts5(
    text,
    content = 'content_segments', content_rowid = 'id',
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TABLE persons (
    id               TEXT PRIMARY KEY,
    canonical_name   TEXT NOT NULL,
    moniker          TEXT,
    bio              TEXT,
    avatar_url       TEXT,
    trading_style    TEXT,
    primary_markets  TEXT,
    verified_records TEXT,
    visibility       TEXT NOT NULL DEFAULT 'public' CHECK (visibility IN ('public','private_source')),
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged')),
    merged_into      TEXT REFERENCES persons(id),
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
, avatar_path TEXT, avatar_sha256 TEXT, avatar_mime TEXT, avatar_fetched_at TEXT, profession TEXT CHECK (profession IS NULL OR profession IN
  ('trader','portfolio_manager','investor','executive','founder','economist','academic','researcher','analyst','strategist',
   'author','journalist','educator','regulator','central_banker','other')), affiliation TEXT, domains TEXT, homepage TEXT, relevance TEXT, external_ids TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(external_ids)));
CREATE TABLE person_aliases (
    alias_key  TEXT NOT NULL,
    alias      TEXT NOT NULL,
    platform   TEXT NOT NULL DEFAULT '',
    person_id  TEXT NOT NULL REFERENCES persons(id),
    PRIMARY KEY (alias_key, platform)
);
CREATE TABLE person_appearances (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id        TEXT NOT NULL REFERENCES persons(id),
    content_id       TEXT REFERENCES contents(id),
    source_id        TEXT REFERENCES sources(id),
    role             TEXT NOT NULL CHECK (role IN ('owner','guest','host','co_host','author','co_author',
                                                    'commenter','member','archive','mentioned')),
    match_confidence REAL NOT NULL DEFAULT 1.0,
    match_status     TEXT NOT NULL DEFAULT 'confirmed' CHECK (match_status IN ('confirmed','needs_review','rejected')),
    evidence         TEXT,
    run_id           INTEGER REFERENCES agent_runs(id),
    created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (person_id, content_id, source_id, role)
);
CREATE VIRTUAL TABLE persons_fts USING fts5(person_id UNINDEXED, names, bio,
    tokenize = "unicode61 remove_diacritics 2");
CREATE TABLE vocabulary (
    term          TEXT PRIMARY KEY CHECK (term GLOB '[a-z0-9]*' AND term NOT GLOB '*[^a-z0-9_]*'),
    label         TEXT NOT NULL,
    facet         TEXT NOT NULL CHECK (facet IN ('indicator','pattern','setup','order_type','timeframe','metric',
                                                  'concept','instrument','market','event','risk','psychology',
                                                  'process','asset_class','data','tool')),
    aliases_json  TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases_json)),
    broader       TEXT REFERENCES vocabulary(term),
    definition    TEXT,
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged')),
    merged_into   TEXT REFERENCES vocabulary(term),
    run_id        INTEGER REFERENCES agent_runs(id),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE VIRTUAL TABLE vocabulary_fts USING fts5(term, label, aliases, definition,
    tokenize = "unicode61 remove_diacritics 2 tokenchars '_'");
CREATE TABLE knowledge_cards (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    card_version         INTEGER NOT NULL,
    kind                 TEXT NOT NULL CHECK (kind IN ('rule','setup','observation','mechanism','definition','metric','practice')),
    domain               TEXT NOT NULL CHECK (domain IN ('trading_strategy','stock_market','market_microstructure',
                             'macro_economics','valuation','risk_management','psychology','quant_research',
                             'derivatives','crypto','forex','fixed_income','general_finance')),
    category             TEXT NOT NULL CHECK (category IN ('setup_and_screening','entry_and_execution','trade_management',
                             'risk_and_sizing','psychology_and_review','market_dynamics','concept','research_method')),
    subject              TEXT NOT NULL,
    claim                TEXT NOT NULL,
    conditions_json      TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(conditions_json)),
    action               TEXT CHECK (action IN ('LONG','SHORT','ADD','EXIT','EXIT_PARTIAL','AVOID','HOLD','SIZE','NONE')),
    horizon              TEXT CHECK (horizon IN ('intraday','overnight','swing_days','swing_weeks','position','n/a')),
    instruments_json     TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(instruments_json)),
    regime_json          TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(regime_json)),
    terms_json           TEXT NOT NULL CHECK (json_valid(terms_json) AND json_array_length(terms_json) >= 1),
    aliases_json         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(aliases_json)),
    entities_json        TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(entities_json)),
    numbers_json         TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(numbers_json)),
    evidence_level       TEXT NOT NULL CHECK (evidence_level IN ('anecdotal','claimed','backtested','audited')),
    invalidation         TEXT,
    notes                TEXT,
    status               TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','merged','retired')),
    merged_into          INTEGER REFERENCES knowledge_cards(id),
    transformer_version  TEXT NOT NULL,
    produced_by          TEXT NOT NULL,
    run_id               INTEGER REFERENCES agent_runs(id),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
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
    stance                 TEXT NOT NULL DEFAULT 'supports' CHECK (stance IN ('supports','refines')),
    run_id                 INTEGER REFERENCES agent_runs(id),
    added_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (card_id, content_id, segment_seq)
);
CREATE TABLE card_links (
    from_card  INTEGER NOT NULL REFERENCES knowledge_cards(id),
    to_card    INTEGER NOT NULL REFERENCES knowledge_cards(id),
    relation   TEXT NOT NULL CHECK (relation IN ('related','contradicts','prerequisite','example_of','refines')),
    rationale  TEXT,
    run_id     INTEGER REFERENCES agent_runs(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (from_card, to_card, relation),
    CHECK (from_card <> to_card)
);
CREATE TABLE card_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id       INTEGER NOT NULL REFERENCES knowledge_cards(id),
    snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json)),
    reason        TEXT NOT NULL,
    run_id        INTEGER REFERENCES agent_runs(id),
    at            TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE dedup_decisions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint        TEXT NOT NULL UNIQUE,
    new_card_json      TEXT NOT NULL CHECK (json_valid(new_card_json)),
    candidate_ids_json TEXT NOT NULL CHECK (json_valid(candidate_ids_json)),
    decision           TEXT NOT NULL CHECK (decision IN ('same','refines','related','contradicts','new')),
    target_card        INTEGER REFERENCES knowledge_cards(id),
    result_card        INTEGER NOT NULL REFERENCES knowledge_cards(id),
    rationale          TEXT NOT NULL,
    produced_by        TEXT NOT NULL,
    run_id             INTEGER REFERENCES agent_runs(id),
    reviewed           TEXT CHECK (reviewed IN ('agreed','overturned')),
    review_note        TEXT,
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE VIRTUAL TABLE knowledge_cards_fts USING fts5(
    subject, claim, conditions, terms, aliases, entities, quotes,
    tokenize = "porter unicode61 remove_diacritics 2 tokenchars '_'"
);
CREATE TABLE person_skills (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id            TEXT NOT NULL REFERENCES persons(id),
    skill_name           TEXT NOT NULL,
    category             TEXT NOT NULL CHECK (category IN ('overview','setup_and_screening','entry_and_execution',
                             'trade_management','risk_and_sizing','psychology_and_review','checklists')),
    title                TEXT NOT NULL,
    summary              TEXT,
    content_markdown     TEXT NOT NULL,
    rules_json           TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(rules_json)),
    source_card_ids_json TEXT NOT NULL CHECK (json_valid(source_card_ids_json)),
    produced_by          TEXT NOT NULL,
    run_id               INTEGER REFERENCES agent_runs(id),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (person_id, skill_name, category)
);
CREATE VIRTUAL TABLE person_skills_fts USING fts5(skill_name, category, title, summary, content_markdown,
    content = 'person_skills', content_rowid = 'id',
    tokenize = "porter unicode61 remove_diacritics 2 tokenchars '_'");
CREATE TABLE explore_queue (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    target          TEXT NOT NULL,
    target_kind     TEXT NOT NULL CHECK (target_kind IN ('url','handle','source','content','query','person','book','paper')),
    platform        TEXT NOT NULL DEFAULT '',
    action          TEXT NOT NULL DEFAULT 'fetch' CHECK (action IN ('fetch','list','profile','search','crawl_source')),
    origin          TEXT NOT NULL CHECK (origin IN ('user','mention','gap','history','citation','person_crosslink',
                                                    'search_result','source_refresh','retry')),
    origin_ref      TEXT,
    reason          TEXT,
    priority        REAL NOT NULL DEFAULT 0.5 CHECK (priority BETWEEN 0 AND 1),
    status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','done','failed','deferred','skipped')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    not_before      TEXT,
    last_error      TEXT,
    run_id          INTEGER REFERENCES agent_runs(id),
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (target, platform, action)
);
CREATE TABLE knowledge_gaps (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    query                TEXT NOT NULL,
    query_card_json      TEXT CHECK (query_card_json IS NULL OR json_valid(query_card_json)),
    verdict              TEXT NOT NULL CHECK (verdict IN ('no_answer','weak_answer','conflicting')),
    status               TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','exploring','filled','wont_fill')),
    filled_by_cards_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(filled_by_cards_json)),
    asked_count          INTEGER NOT NULL DEFAULT 1,
    run_id               INTEGER REFERENCES agent_runs(id),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE history_entries (
    url           TEXT PRIMARY KEY,
    title         TEXT,
    visit_count   INTEGER,
    last_visit_at TEXT,
    bundle_id     TEXT,
    triage        TEXT NOT NULL DEFAULT 'pending' CHECK (triage IN ('pending','queued','not_relevant'))
);
CREATE TABLE browser_sessions (
    domain          TEXT PRIMARY KEY,
    platform        TEXT,
    cookie_count    INTEGER NOT NULL,
    earliest_expiry TEXT,
    has_local_storage INTEGER NOT NULL DEFAULT 0,
    bundle_id       TEXT NOT NULL,
    imported_at     TEXT NOT NULL,
    verified_at     TEXT,
    login_state     TEXT NOT NULL DEFAULT 'unknown' CHECK (login_state IN ('logged_in','logged_out','checkpoint','unknown'))
);
CREATE TABLE budget_usage (
    platform     TEXT NOT NULL,
    window_kind  TEXT NOT NULL CHECK (window_kind IN ('minute','hour','day')),
    window_start TEXT NOT NULL,
    count        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (platform, window_kind, window_start)
);
CREATE TABLE lessons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER REFERENCES agent_runs(id),
    skill       TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('data_fix','vocabulary','few_shot','instruction','script_bug','platform_change','other')),
    observation TEXT NOT NULL,
    evidence    TEXT,
    proposal    TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','applied','proposed','rejected','duplicate')),
    ref         TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type TEXT NOT NULL CHECK (target_type IN ('card','answer','person_match','dedup','person_skill','gap')),
    target_id   TEXT NOT NULL,
    rating      INTEGER NOT NULL CHECK (rating IN (-1,0,1)),
    comment     TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','handled')),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE legacy_id_map (kind TEXT NOT NULL, old_id TEXT NOT NULL, new_id TEXT, PRIMARY KEY (kind, old_id));
CREATE TABLE embeddings (
    kind       TEXT NOT NULL CHECK (kind IN ('card','segment','person','skill')),
    ref        TEXT NOT NULL,
    model      TEXT NOT NULL,
    dim        INTEGER NOT NULL,
    text_hash  TEXT NOT NULL,
    vector     BLOB NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (kind, ref, model)
);
CREATE TABLE segment_translations (
    content_id TEXT NOT NULL REFERENCES contents(id),
    seq        INTEGER NOT NULL,
    source_lang TEXT,
    text_en    TEXT NOT NULL,
    run_id     INTEGER REFERENCES agent_runs(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (content_id, seq)
);
CREATE TABLE seen_items (
    key         TEXT PRIMARY KEY,
    platform    TEXT NOT NULL,
    kind        TEXT,
    url         TEXT,
    title       TEXT,
    source_id   TEXT,
    status      TEXT NOT NULL DEFAULT 'seen' CHECK (status IN ('seen','queued','fetched','skipped','failed')),
    note        TEXT,
    times_seen  INTEGER NOT NULL DEFAULT 1,
    first_seen  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    last_seen   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    run_id      INTEGER REFERENCES agent_runs(id)
);
CREATE TABLE person_images (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id   TEXT NOT NULL REFERENCES persons(id),
    kind        TEXT NOT NULL DEFAULT 'avatar' CHECK (kind IN ('avatar','banner','photo','logo')),
    platform    TEXT,
    source_url  TEXT NOT NULL,
    path        TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    mime        TEXT,
    width       INTEGER,
    height      INTEGER,
    bytes       INTEGER,
    fetched_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    run_id      INTEGER REFERENCES agent_runs(id),
    UNIQUE (person_id, sha256)
);
CREATE TABLE person_links (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id     TEXT NOT NULL REFERENCES persons(id),
    url           TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('website','social','video','audio','newsletter','code','paper','scholar','wiki','course','book','store','other')),
    platform      TEXT NOT NULL DEFAULT '',
    handle        TEXT,
    label         TEXT,
    confidence    REAL NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    match_status  TEXT NOT NULL DEFAULT 'confirmed' CHECK (match_status IN ('confirmed','needs_review','rejected')),
    evidence      TEXT,
    source_id     TEXT REFERENCES sources(id),
    run_id        INTEGER REFERENCES agent_runs(id),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    UNIQUE (person_id, url)
);
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (1, 'initial_schema', '2026-12-25 11:27:16');
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (2, 'add_skill_classification', '2026-12-25 11:27:16');
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (3, 'v2_schema', '2026-12-25 11:27:16');
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (4, 'embeddings_seen_avatars', '2026-12-25 11:27:16');
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (5, 'source_media', '2026-12-25 11:27:16');
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (6, 'people_profession', '2026-12-25 11:27:16');
INSERT INTO "schema_migrations" (version, name, applied_at) VALUES (7, 'person_links', '2026-12-25 11:27:16');
INSERT INTO "agent_runs" (id, skill, goal, harness, model, parent_run_id, started_at, finished_at, outcome, stats_json, errors_json) VALUES (1, 'migration', '003_v2_schema', 'manual', NULL, NULL, '2026-12-25T11:27:16Z', NULL, 'success', '{}', '[]');
INSERT INTO "agent_runs" (id, skill, goal, harness, model, parent_run_id, started_at, finished_at, outcome, stats_json, errors_json) VALUES (2, 'init', 'load vocabulary seed', 'manual', NULL, NULL, '2026-12-25T11:27:16Z', '2026-12-25T11:27:16Z', 'success', '{"terms":5}', '[]');
INSERT INTO "agent_runs" (id, skill, goal, harness, model, parent_run_id, started_at, finished_at, outcome, stats_json, errors_json) VALUES (3, 'demo', 'old data', 'manual', 'none', NULL, '2026-12-25T11:27:16Z', '2026-12-25T11:27:19Z', 'success', '{}', '[]');
INSERT INTO "agent_runs" (id, skill, goal, harness, model, parent_run_id, started_at, finished_at, outcome, stats_json, errors_json) VALUES (4, 'finsocnet-cli', 'explore add https://www.reddit.com/r/swingtrading', 'manual', 'user', NULL, '2026-12-25T11:27:19Z', '2026-12-25T11:27:19Z', 'success', '{"queued":1}', '[]');
INSERT INTO "contents" (id, source_id, platform, content_type, url, title, description, author_handle, author_platform_user_id, person_id, published_at, language, duration_sec, metrics_json, links_json, mentions_json, media_json, extra_json, parent_content_id, raw_path, fetch_method, fetched_at, content_hash, duplicate_of, process_status, processed_upto_seq, cards_count, processed_with, processed_at, process_error, summary, created_at, updated_at) VALUES ('youtube:abc123def45', NULL, 'youtube', 'video', 'https://www.youtube.com/watch?v=abc123def45', 'Selling into strength', NULL, NULL, NULL, NULL, NULL, NULL, NULL, '{}', '[]', '[]', '[]', '{}', NULL, NULL, 'yt-dlp', '2026-12-25T11:27:17Z', '4b65110c95593479781c5ae9673f20384f5f4f0ad00ece3547390ac3178fb3a1', NULL, 'new', -1, 0, NULL, NULL, NULL, NULL, '2026-12-25T11:27:17Z', '2026-12-25T11:27:17Z');
INSERT INTO "content_segments" (id, content_id, seq, kind, locator_json, author_handle, person_id, speaker_hint, text) VALUES (1, 'youtube:abc123def45', 0, 'transcript', '{"start_sec":0,"end_sec":20}', NULL, NULL, NULL, 'so what I do is, once it''s up like 3, 4 days after the breakout I sell a third, a quarter maybe,');
INSERT INTO "content_segments" (id, content_id, seq, kind, locator_json, author_handle, person_id, speaker_hint, text) VALUES (2, 'youtube:abc123def45', 1, 'transcript', '{"start_sec":20,"end_sec":40}', NULL, NULL, NULL, 'and then the rest I just trail with the 10-day, and if it closes below the 10 I''m out. On slower names I use the 20.');
INSERT INTO segments_fts(segments_fts) VALUES ('rebuild');
INSERT INTO "persons" (id, canonical_name, moniker, bio, avatar_url, trading_style, primary_markets, verified_records, visibility, status, merged_into, created_at, updated_at, avatar_path, avatar_sha256, avatar_mime, avatar_fetched_at, profession, affiliation, domains, homepage, relevance, external_ids) VALUES ('example-swing-trader', 'Example Swing Trader', NULL, NULL, NULL, NULL, NULL, NULL, 'public', 'active', NULL, '2026-12-25T11:27:17Z', '2026-12-25T11:27:17Z', NULL, NULL, NULL, NULL, 'other', NULL, NULL, NULL, NULL, '{}');
INSERT INTO "person_aliases" (alias_key, alias, platform, person_id) VALUES ('example swing trader', 'Example Swing Trader', '', 'example-swing-trader');
INSERT INTO "person_appearances" (id, person_id, content_id, source_id, role, match_confidence, match_status, evidence, run_id, created_at) VALUES (1, 'example-swing-trader', 'youtube:abc123def45', NULL, 'owner', 0.95, 'confirmed', 'card citation', 3, '2026-12-25T11:27:18Z');
INSERT INTO "persons_fts" (rowid, person_id, names, bio) VALUES (1, 'example-swing-trader', 'Example Swing Trader  Example Swing Trader', '');
INSERT INTO "vocabulary" (term, label, facet, aliases_json, broader, definition, status, merged_into, run_id, created_at) VALUES ('ma_10', '10-period moving average (type unspecified)', 'indicator', '["10 MA","10-day","the 10","10 day moving average"]', NULL, '10-period moving average when EMA/SMA is not stated.', 'active', NULL, 2, '2026-12-25T11:27:16Z');
INSERT INTO "vocabulary" (term, label, facet, aliases_json, broader, definition, status, merged_into, run_id, created_at) VALUES ('breakout', 'breakout', 'pattern', '["break out","breaking out","phá vỡ","phá đỉnh"]', NULL, 'Price moving above resistance or a range high.', 'active', NULL, 2, '2026-12-25T11:27:16Z');
INSERT INTO "vocabulary" (term, label, facet, aliases_json, broader, definition, status, merged_into, run_id, created_at) VALUES ('tf_daily', 'daily chart', 'timeframe', '["daily","D1","khung ngày"]', NULL, NULL, 'active', NULL, 2, '2026-12-25T11:27:16Z');
INSERT INTO "vocabulary" (term, label, facet, aliases_json, broader, definition, status, merged_into, run_id, created_at) VALUES ('partial_profit', 'partial profit', 'concept', '["take partials","sell a portion","scale out partially","chốt lời một phần"]', NULL, NULL, 'active', NULL, 2, '2026-12-25T11:27:16Z');
INSERT INTO "vocabulary" (term, label, facet, aliases_json, broader, definition, status, merged_into, run_id, created_at) VALUES ('trailing_stop', 'trailing stop', 'risk', '["trail","trailing","trail the stop"]', NULL, 'Stop that follows price to lock in gains.', 'active', NULL, 2, '2026-12-25T11:27:16Z');
INSERT INTO "vocabulary_fts" (rowid, term, label, aliases, definition) VALUES (1, 'ma_10', '10-period moving average (type unspecified)', '10 MA ; 10-day ; the 10 ; 10 day moving average', '10-period moving average when EMA/SMA is not stated.');
INSERT INTO "vocabulary_fts" (rowid, term, label, aliases, definition) VALUES (2, 'breakout', 'breakout', 'break out ; breaking out ; phá vỡ ; phá đỉnh', 'Price moving above resistance or a range high.');
INSERT INTO "vocabulary_fts" (rowid, term, label, aliases, definition) VALUES (3, 'tf_daily', 'daily chart', 'daily ; D1 ; khung ngày', '');
INSERT INTO "vocabulary_fts" (rowid, term, label, aliases, definition) VALUES (4, 'partial_profit', 'partial profit', 'take partials ; sell a portion ; scale out partially ; chốt lời một phần', '');
INSERT INTO "vocabulary_fts" (rowid, term, label, aliases, definition) VALUES (5, 'trailing_stop', 'trailing stop', 'trail ; trailing ; trail the stop', 'Stop that follows price to lock in gains.');
INSERT INTO "knowledge_cards" (id, card_version, kind, domain, category, subject, claim, conditions_json, action, horizon, instruments_json, regime_json, terms_json, aliases_json, entities_json, numbers_json, evidence_level, invalidation, notes, status, merged_into, transformer_version, produced_by, run_id, created_at, updated_at) VALUES (1, 1, 'rule', 'trading_strategy', 'trade_management', 'partial profit then moving-average trailing exit after breakout', 'IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position THEN EXIT remainder UNTIL first tf_daily close below ma_10', '["position entered on breakout","3-5 trading days since entry"]', 'EXIT_PARTIAL', 'swing_weeks', '["equities"]', '[]', '["breakout","partial_profit","trailing_stop","ma_10","tf_daily"]', '["10-day","sell a third"]', '[]', '{"partial_fraction":"1/4-1/3","partial_after_days":"3-5"}', 'claimed', NULL, NULL, 'active', NULL, 'kt-1.0', 'manual/none', 3, '2026-12-25T11:27:18Z', '2026-12-25T11:27:18Z');
INSERT INTO "card_citations" (id, card_id, content_id, segment_seq, locator_json, person_id, author_handle, speaker_role, attribution_confidence, quote, quote_verified, stance, run_id, added_at) VALUES (1, 1, 'youtube:abc123def45', 0, '{"start_sec":0,"end_sec":20}', 'example-swing-trader', NULL, 'owner', 0.95, 'once it''s up like 3, 4 days after the breakout I sell a third, a quarter maybe', 1, 'supports', 3, '2026-12-25T11:27:18Z');
INSERT INTO "dedup_decisions" (id, fingerprint, new_card_json, candidate_ids_json, decision, target_card, result_card, rationale, produced_by, run_id, reviewed, review_note, created_at) VALUES (1, '3c17d936da842915b7b3cfe635b1b80af2b69944', '{"card_version":1,"kind":"rule","domain":"trading_strategy","category":"trade_management","subject":"partial profit then moving-average trailing exit after breakout","claim":"IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position THEN EXIT remainder UNTIL first tf_daily close below ma_10","conditions":["position entered on breakout","3-5 trading days since entry"],"action":"EXIT_PARTIAL","horizon":"swing_weeks","instruments":["equities"],"regime":[],"terms":["breakout","partial_profit","trailing_stop","ma_10","tf_daily"],"aliases":["10-day","sell a third"],"entities":[],"numbers":{"partial_fraction":"1/4-1/3","partial_after_days":"3-5"},"evidence_level":"claimed","invalidation":null,"notes":null,"citation":{"content_id":"youtube:abc123def45","segment_seq":0,"quote":"once it''s up like 3, 4 days after the breakout I sell a third, a quarter maybe","speaker":{"person_id":"example-swing-trader","handle":null,"role":"owner","confidence":0.95}}}', '[]', 'new', NULL, 1, 'no candidates', 'manual/none', 3, NULL, NULL, '2026-12-25T11:27:18Z');
INSERT INTO "knowledge_cards_fts" (rowid, subject, claim, conditions, terms, aliases, entities, quotes) VALUES (1, 'partial profit then moving-average trailing exit after breakout', 'IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position THEN EXIT remainder UNTIL first tf_daily close below ma_10', 'position entered on breakout ; 3-5 trading days since entry', 'breakout partial_profit trailing_stop ma_10 tf_daily', '10-day ; sell a third', '', 'once it''s up like 3, 4 days after the breakout I sell a third, a quarter maybe');
INSERT INTO person_skills_fts(person_skills_fts) VALUES ('rebuild');
INSERT INTO "explore_queue" (id, target, target_kind, platform, action, origin, origin_ref, reason, priority, status, attempts, not_before, last_error, run_id, created_at, updated_at) VALUES (1, 'https://www.reddit.com/r/swingtrading', 'url', 'reddit', 'profile', 'user', NULL, 'added by the user', 0.95, 'pending', 0, NULL, NULL, 4, '2026-12-25T11:27:19Z', '2026-12-25T11:27:19Z');
INSERT INTO "knowledge_gaps" (id, query, query_card_json, verdict, status, filled_by_cards_json, asked_count, run_id, created_at, updated_at) VALUES (1, 'Do traders hold winners overnight?', NULL, 'no_answer', 'open', '[]', 1, 3, '2026-12-25T11:27:18Z', '2026-12-25T11:27:18Z');
INSERT INTO "embeddings" (kind, ref, model, dim, text_hash, vector, created_at) VALUES ('card', '1', 'hashing-512', 512, 'd4f83017ae4ea679110185252ab2a3f616d9c754', X'0000000025AC8B3E000000000000000000000000000000000000000000000000000000000000000025AC0BBE00000000000000000000000000000000000000000000000025AC0B3E000000000000000000000000000000000000000000000000000000000000000025AC8BBD000000000000000000000000000000000000000025AC8B3D00000000000000000000000025AC8B3D0000000000000000000000000000000000000000000000000000000025AC8B3D000000000000000025AC8BBD25AC8BBD0000000025AC8B3D0000000000000000000000000000000000000000000000000000000025AC0BBE00000000000000000000000025AC0B3E000000000000000000000000000000000000000025AC0BBE00000000000000000000000025AC8BBD25AC0BBE00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC0BBE00000000000000000000000025AC0B3E25AC8BBD000000000000000025AC8B3D0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8B3D0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8B3D0000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8BBD0000000000000000000000000000000000000000000000000000000025AC8B3D000000000000000000000000000000000000000000000000000000000000000025AC8BBD000000000000000025AC8B3D000000000000000000000000000000000000000025AC8BBD000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8BBD0000000025AC8BBD25AC8BBD25AC8BBD000000000000000025AC8B3D00000000000000000000000025AC8B3D00000000000000000000000025AC8BBD00000000000000000000000000000000000000000000000025AC8BBD00000000000000000000000000000000388251BE00000000000000000000000025AC8B3D000000000000000000000000000000000000000025AC8B3D0000000000000000000000000000000025AC8BBD000000000000000000000000000000000000000000000000000000000000000025AC0B3E00000000000000000000000000000000000000000000000025AC8BBD0000000000000000000000000000000025AC8B3D00000000000000000000000025AC8B3D0000000000000000000000003882513E000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000003882513E00000000000000000000000025AC8B3D00000000000000000000000000000000000000000000000000000000000000000000000025AC8BBD000000000000000000000000000000000000000025AC8BBD000000003882513E0000000000000000000000000000000025AC8BBD000000000000000025AC8BBD25AC8B3D00000000000000000000000000000000000000000000000025AC8B3D25AC8B3D25AC0B3E000000000000000025AC8B3D0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8BBD0000000000000000000000000000000000000000388251BE00000000000000000000000025AC0B3E25AC8BBD0000000025AC8BBD000000000000000000000000000000000000000025AC8BBD00000000000000003882513E25AC8BBD0000000025AC8BBD0000000000000000000000000000000000000000000000000000000025AC8B3D0000000025AC8B3D0000000000000000000000000000000000000000000000000000000025AC8B3D25AC8B3D0000000000000000000000000000000000000000000000000000000025AC0B3E0000000025AC8BBD25AC8B3D25AC8B3D0000000000000000000000000000000025AC8B3D000000000000000025AC8BBD000000000000000000000000000000003882513E000000000000000000000000000000000000000000000000000000000000000025AC8B3D25AC8B3D00000000000000000000000025AC8BBD000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8BBD000000000000000000000000000000000000000025AC8B3D000000000000000000000000000000000000000025AC8B3D25AC8BBE0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000025AC8BBD000000000000000025AC8B3D000000000000000000000000000000000000000025AC0BBE25AC0BBE00000000000000000000000025AC8B3D0000000000000000000000000000000000000000000000000000000000000000', '2026-12-25T11:27:18Z');
INSERT INTO "embeddings" (kind, ref, model, dim, text_hash, vector, created_at) VALUES ('person', 'example-swing-trader', 'hashing-512', 512, '2fa29b2b8fe70f918fbf957ff4d31e2d4ddcdded', X'0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000002EF9E43E000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000002EF9E43E000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000002EF9E43E0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000002EF9E4BE00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000002EF9E4BE0000000000000000', '2026-12-25T11:27:18Z');
DELETE FROM sqlite_sequence;
INSERT INTO sqlite_sequence VALUES ('agent_runs', 4);
INSERT INTO sqlite_sequence VALUES ('content_segments', 2);
INSERT INTO sqlite_sequence VALUES ('knowledge_cards', 1);
INSERT INTO sqlite_sequence VALUES ('card_citations', 1);
INSERT INTO sqlite_sequence VALUES ('person_appearances', 1);
INSERT INTO sqlite_sequence VALUES ('dedup_decisions', 1);
INSERT INTO sqlite_sequence VALUES ('knowledge_gaps', 1);
INSERT INTO sqlite_sequence VALUES ('explore_queue', 1);
CREATE INDEX idx_contents_user ON "legacy_contents"(user_id);
CREATE INDEX idx_contents_platform ON "legacy_contents"(platform);
CREATE INDEX idx_hypotheses_content ON "legacy_hypotheses"(content_id);
CREATE INDEX idx_hypotheses_user ON "legacy_hypotheses"(user_id);
CREATE INDEX idx_hypotheses_category ON "legacy_hypotheses"(category);
CREATE INDEX idx_hypotheses_direction ON "legacy_hypotheses"(direction);
CREATE INDEX idx_skills_type ON "legacy_skills"(skill_type);
CREATE INDEX idx_sources_platform ON sources(platform);
CREATE INDEX idx_sources_person   ON sources(person_id);
CREATE INDEX idx_contents_source ON contents(source_id);
CREATE INDEX idx_contents_status ON contents(process_status);
CREATE INDEX idx_contents_hash   ON contents(content_hash);
CREATE INDEX idx_contents_person ON contents(person_id);
CREATE INDEX idx_segments_person ON content_segments(person_id);
CREATE TRIGGER segments_ai AFTER INSERT ON content_segments BEGIN
  INSERT INTO segments_fts(rowid, text) VALUES (NEW.id, NEW.text);
END;
CREATE TRIGGER segments_ad AFTER DELETE ON content_segments BEGIN
  INSERT INTO segments_fts(segments_fts, rowid, text) VALUES ('delete', OLD.id, OLD.text);
END;
CREATE TRIGGER segments_au AFTER UPDATE OF text ON content_segments BEGIN
  INSERT INTO segments_fts(segments_fts, rowid, text) VALUES ('delete', OLD.id, OLD.text);
  INSERT INTO segments_fts(rowid, text) VALUES (NEW.id, NEW.text);
END;
CREATE INDEX idx_alias_person ON person_aliases(person_id);
CREATE TRIGGER persons_fts_ai AFTER INSERT ON persons BEGIN
  DELETE FROM persons_fts WHERE person_id = NEW.id;
  INSERT INTO persons_fts(person_id, names, bio)
  SELECT p.id,
         p.canonical_name || ' ' || COALESCE(p.moniker, '') || ' ' ||
           COALESCE((SELECT group_concat(alias, ' ') FROM person_aliases WHERE person_id = p.id), ''),
         COALESCE(p.bio, '')
  FROM persons p WHERE p.id = NEW.id;
END;
CREATE TRIGGER persons_fts_au AFTER UPDATE ON persons BEGIN
  DELETE FROM persons_fts WHERE person_id = OLD.id;
  DELETE FROM persons_fts WHERE person_id = NEW.id;
  INSERT INTO persons_fts(person_id, names, bio)
  SELECT p.id,
         p.canonical_name || ' ' || COALESCE(p.moniker, '') || ' ' ||
           COALESCE((SELECT group_concat(alias, ' ') FROM person_aliases WHERE person_id = p.id), ''),
         COALESCE(p.bio, '')
  FROM persons p WHERE p.id = NEW.id;
END;
CREATE TRIGGER persons_fts_ad AFTER DELETE ON persons BEGIN
  DELETE FROM persons_fts WHERE person_id = OLD.id;
END;
CREATE TRIGGER aliases_fts_ai AFTER INSERT ON person_aliases BEGIN
  DELETE FROM persons_fts WHERE person_id = NEW.person_id;
  INSERT INTO persons_fts(person_id, names, bio)
  SELECT p.id,
         p.canonical_name || ' ' || COALESCE(p.moniker, '') || ' ' ||
           COALESCE((SELECT group_concat(alias, ' ') FROM person_aliases WHERE person_id = p.id), ''),
         COALESCE(p.bio, '')
  FROM persons p WHERE p.id = NEW.person_id;
END;
CREATE TRIGGER aliases_fts_ad AFTER DELETE ON person_aliases BEGIN
  DELETE FROM persons_fts WHERE person_id = OLD.person_id;
  INSERT INTO persons_fts(person_id, names, bio)
  SELECT p.id,
         p.canonical_name || ' ' || COALESCE(p.moniker, '') || ' ' ||
           COALESCE((SELECT group_concat(alias, ' ') FROM person_aliases WHERE person_id = p.id), ''),
         COALESCE(p.bio, '')
  FROM persons p WHERE p.id = OLD.person_id;
END;
CREATE TRIGGER vocabulary_fts_ai AFTER INSERT ON vocabulary BEGIN
  INSERT INTO vocabulary_fts(rowid, term, label, aliases, definition)
  VALUES (NEW.rowid, NEW.term, NEW.label,
          COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(NEW.aliases_json)), ''),
          COALESCE(NEW.definition, ''));
END;
CREATE TRIGGER vocabulary_fts_au AFTER UPDATE ON vocabulary BEGIN
  DELETE FROM vocabulary_fts WHERE rowid = OLD.rowid;
  INSERT INTO vocabulary_fts(rowid, term, label, aliases, definition)
  VALUES (NEW.rowid, NEW.term, NEW.label,
          COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(NEW.aliases_json)), ''),
          COALESCE(NEW.definition, ''));
END;
CREATE TRIGGER vocabulary_fts_ad AFTER DELETE ON vocabulary BEGIN
  DELETE FROM vocabulary_fts WHERE rowid = OLD.rowid;
END;
CREATE INDEX idx_cards_status   ON knowledge_cards(status);
CREATE INDEX idx_cards_category ON knowledge_cards(category);
CREATE INDEX idx_citations_card    ON card_citations(card_id);
CREATE INDEX idx_citations_person  ON card_citations(person_id);
CREATE INDEX idx_citations_content ON card_citations(content_id);
CREATE TRIGGER cards_fts_ai AFTER INSERT ON knowledge_cards BEGIN
  INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
  SELECT k.id, k.subject, k.claim,
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.terms_json)), ''),
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.entities_json)), ''),
    COALESCE((SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id), '')
  FROM knowledge_cards k WHERE k.id = NEW.id;
END;
CREATE TRIGGER cards_fts_au AFTER UPDATE ON knowledge_cards BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid = OLD.id;
  INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
  SELECT k.id, k.subject, k.claim,
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.terms_json)), ''),
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.entities_json)), ''),
    COALESCE((SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id), '')
  FROM knowledge_cards k WHERE k.id = NEW.id;
END;
CREATE TRIGGER cards_fts_ad AFTER DELETE ON knowledge_cards BEGIN
  DELETE FROM knowledge_cards_fts WHERE rowid = OLD.id;
END;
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
  FROM knowledge_cards k WHERE k.id = OLD.card_id;
  INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
  SELECT k.id, k.subject, k.claim,
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.terms_json)), ''),
    COALESCE((SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), ''),
    COALESCE((SELECT group_concat(value, ' ')   FROM json_each(k.entities_json)), ''),
    COALESCE((SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id), '')
  FROM knowledge_cards k WHERE k.id = NEW.card_id;
END;
CREATE TRIGGER person_skills_ai AFTER INSERT ON person_skills BEGIN
  INSERT INTO person_skills_fts(rowid, skill_name, category, title, summary, content_markdown)
  VALUES (NEW.id, NEW.skill_name, NEW.category, NEW.title, NEW.summary, NEW.content_markdown);
END;
CREATE TRIGGER person_skills_ad AFTER DELETE ON person_skills BEGIN
  INSERT INTO person_skills_fts(person_skills_fts, rowid, skill_name, category, title, summary, content_markdown)
  VALUES ('delete', OLD.id, OLD.skill_name, OLD.category, OLD.title, OLD.summary, OLD.content_markdown);
END;
CREATE TRIGGER person_skills_au AFTER UPDATE ON person_skills BEGIN
  INSERT INTO person_skills_fts(person_skills_fts, rowid, skill_name, category, title, summary, content_markdown)
  VALUES ('delete', OLD.id, OLD.skill_name, OLD.category, OLD.title, OLD.summary, OLD.content_markdown);
  INSERT INTO person_skills_fts(rowid, skill_name, category, title, summary, content_markdown)
  VALUES (NEW.id, NEW.skill_name, NEW.category, NEW.title, NEW.summary, NEW.content_markdown);
END;
CREATE VIEW card_stats AS
SELECT k.id AS card_id,
       COUNT(c.id)                         AS citations,
       COUNT(DISTINCT c.person_id)         AS persons,
       COUNT(DISTINCT c.content_id)        AS contents,
       (SELECT COUNT(*) FROM card_links l
         WHERE l.relation = 'contradicts' AND (l.from_card = k.id OR l.to_card = k.id)) AS contradictions
FROM knowledge_cards k LEFT JOIN card_citations c ON c.card_id = k.id
GROUP BY k.id;
CREATE VIEW person_stats AS
SELECT p.id AS person_id,
       (SELECT COUNT(DISTINCT card_id) FROM card_citations WHERE person_id = p.id) AS cards,
       (SELECT COUNT(*) FROM person_appearances WHERE person_id = p.id AND match_status = 'confirmed') AS appearances,
       (SELECT COUNT(*) FROM sources WHERE person_id = p.id) AS sources
FROM persons p WHERE p.status = 'active';
CREATE INDEX idx_embeddings_model ON embeddings(model, kind);
CREATE INDEX idx_seen_platform ON seen_items(platform, status);
CREATE INDEX idx_seen_source ON seen_items(source_id);
CREATE INDEX idx_person_images_person ON person_images(person_id, kind);
CREATE INDEX idx_persons_profession ON persons(profession);
CREATE INDEX idx_person_links_person ON person_links(person_id);
CREATE INDEX idx_person_links_platform ON person_links(platform);
COMMIT;
