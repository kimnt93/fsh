# 09 — Status Checklist (done / missing)

> **Last checked:** 2026-10-28, on `main` (all eight phases implemented; 236+ offline tests green). What is **not** done is listed under 2.x and 3.
> **Who updates it:** the implementing agent ticks items at the end of each phase (same branch as the phase) and updates the date; the reviewer checks the ticks against the acceptance tests in `08-phases.md`.
> **Since then:** FSH-05 removed the session bridge, the open browser port, REA, the site recipes and the readers of closed sites (`README.md` §5.3). Ticks below that name them are history.
> Legend: `[x]` done and verified · `[~]` partly done (note says what is left) · `[ ]` missing.

## Summary

| Phase | Spec | SKILL.md + references | Code | Tests / acceptance |
|---|---|---|---|---|
| 0 Foundation and cleanup | [x] | [x] knowledge-db | [x] | [~] 30 tests green; migration 003 run on a copy, real DB awaiting your approval |
| 1 Knowledge core | [x] | [x] transformer, dedup, search, miner | [x] | [~] 69 tests green; agent acceptance runs happen with the legacy conversion (Phase 2) |
| 2 Persons and legacy conversion | [x] | [x] matcher, synthesizer, explorer | [x] | [~] conversion done; deleting the legacy folders waits for your approval of `specs/improvements/legacy-conversion.md` |
| 3 Agent browser and session bridge | [x] | replaced | replaced | replaced by the login window (FSH-05), and that by the import and the Firefox of fsh (`04-sessions-browser.md`, FSH-19) |
| 4 P1 platform skills (15) | [x] | [x] all 15 | [x] | [~] fixture tests for every adapter; live checks with your accounts pending (see platform notes) |
| 5 Explore, self-improve, eval, skill installer | [x] | [x] source-explorer, self-improver, skill-installer | [x] | [x] eval sets at the spec minimums (author-run, so a regression baseline only); 10 explore steps, the gap loop and a self-improver branch proposal demonstrated (2.6) |
| 6 P2 platform skills (11) | [x] | [x] all 11 | [x] | [~] 5 verified against live APIs/pages, 6 hand-written fixtures only |
| 7 P3 platform skills (7) | [x] | [x] all 7 | [x] | [~] hackernews verified live, the rest hand-written fixtures |
| 8 Harness integration and docs | [x] | [x] finsocnet | [x] | [~] repo invariants and installer tested; real harness smoke test pending |

Bottom line: **all eight phases are implemented on `main`**, 45 skills, 181 offline tests (including a real headless Chromium for the session bridge and web reader). Not done, because it needs you, your accounts or time: live checks of the session-gated adapters, the user review of the legacy conversion (and the deletion of `legacy/`), and the answers in section 3.

### 2.9d Complete CLI, static classifications, web review (docs/goals/2026-10-29-complete-data-and-web.md)

- [x] `kb query|schema` (read-only SQL, enforced by the SQLite authorizer), `kb taxonomy`, `kb person classes|coverage|remove|alias remove|appearance list|remove|link remove`, list filters, `queue remove`; agents never open the database themselves.
- [x] Static classifications for people, cards, content, sources, skills, vocabulary with a catch-all; web filters from `kb taxonomy`; tests tie lists to schemas, migrations and the skills folder.
- [x] Web: one popup frame with an Escape stack, card detail inside the person popup, appearances open stored text, identifier and alias links, loading bar and skeletons.
- [x] Skill `person-explorer`: knowledge sweep with `references/knowledge-sources.md` and `kb person coverage`.
- [ ] Data refill by delegated agents, reviewed against `kb audit`.

---

## 1. Done

### 1.1 Specification
- [x] `specs/README.md`: goals, principles P1–P10, ADR-001…008 (incl. why SQLite only, no Chroma), never-do / always-do rules, skill inventory, architecture, config, open questions.
- [x] `specs/00`–`08`: conventions, database DDL + migration 003 mapping + `kb` CLI, Knowledge Cards, pipelines, sessions and browser, platform skills, explore/improve/eval, harness integration + skill installer, phases.
- [x] Spec self-checks: claim-grammar regex fixed (non-greedy `THEN`) and verified on all examples; example cards validate against grammar and vocabulary.

### 1.2 Skills (`skills/`, 45 folders, every SKILL.md has valid frontmatter, name = folder, description ≤ 1024 chars, all referenced files exist)
- [x] Core: `knowledge-db`, `knowledge-transformer`, `knowledge-dedup`, `knowledge-search`, `market-idea-miner`, `person-matcher`, `person-skill-synthesizer`, `person-skills-explorer`, `session-bridge`, `agent-browser`, `source-explorer`, `self-improver`, `skill-installer`, `finsocnet`.
- [x] Platform P1 (15): `youtube-extractor`, `audio-transcriber`, `podcast-explorer`, `x-explorer`, `reddit-explorer`, `medium-explorer`, `substack-explorer`, `web-searcher`, `google-searcher`, `web-reader`, `document-reader`, `annas-archive-explorer`, `paper-code-explorer` (+ v1 skills rewritten with a *Legacy commands* section).
- [x] Platform P2 (11): `discord-explorer`, `telegram-explorer`, `stackexchange-explorer`, `forum-explorer`, `tradingview-explorer`, `facebook-explorer`, `rss-explorer`, `sec-edgar-explorer`, `research-explorer`, `github-explorer`, `bluesky-explorer`.
- [x] Platform P3 (7): `stocktwits-explorer`, `tiktok-explorer`, `instagram-explorer`, `threads-explorer`, `linkedin-explorer`, `seekingalpha-explorer`, `hackernews-explorer`.
- [x] References: `knowledge-transformer/references/{card_format, claim_grammar, examples (E1–E16), query_examples (Q1–Q9), vocabulary_seed.json (344 terms, validated)}`; `knowledge-dedup/references/decision_examples.md` (D1–D12); `source-explorer/references/dispatch.md`; `skill-installer/references/{link_formats, review_checklist}.md`; `references/platform_notes.md` in all 31 platform skills.

### 1.3 Cleanup
- [x] 9 person rulebook folders moved to `legacy/person-skills/` (not deleted: they had uncommitted edits).
- [x] `hypothesis-miner`, `user-skill-synthesizer`, `skill-curator`, `skill-explorer` moved to `legacy/meta-skills/`.
- [x] `scripts/{batch_pipeline, deep_crawl, rebuild_skills_data}.py`, `data/rebuild_all_person_skills.py`, old guides and v1 schema docs moved to `legacy/`; `legacy/README.md` explains each.
- [x] `fsh strategy <name>` reads `legacy/person-skills/` (verified: `uv run fsh strategy dante`).

### 1.4 v1 that still runs (verified 2026-10-28 unless noted)
- [x] `uv run fsh stats`, `strategy`, `skills` (but see 2.0 #3), `match_person.py list`.
- [~] v1 platform scripts present, not re-run in this review: `youtube-extractor` (2), `audio-transcriber` (2), `x-explorer` (3), `reddit-explorer` (4), `medium-explorer` (4), `web-searcher` (1), `web-reader` (2), `annas-archive-explorer` (3), `paper-code-explorer` (3).
- [x] Data in `data/knowledge.db` (v1 schema, migrations 001–002): contents 5636, users 22, hypotheses 66, skills 22, persons 9, person_appearances 18; `data/transcripts/` 16 files. No `data/chroma_db/`.

---

## 2. Missing

### 2.0 Known problems in the current tree (fix in the phase shown)
1. [x] **Vector code removed** (ADR-001): `finsocnet/search.py`, `knowledge-db/scripts/{db.py, vector_store.py, ingest_idea.py}`, `scripts/embed_server.py` deleted in Phase 0 (the tree was clean, so no uncommitted work was lost; they stay in git history). Side effect: the v1 `search`/`rag` CLI commands and the TUI's semantic search are gone, and `--ingest-db` in 6 v1 platform scripts is broken until Phase 4.
2. [x] **`pyproject.toml`** v2 dependencies; `chromadb`, `sentence-transformers`, `duckduckgo-search` removed; groups `local`, `ocr`, `dev`. `ccl_chromium_reader` is not on PyPI and is left out of `local` (decide in Phase 3, 04 §9).
3. [ ] **`fsh skills` misclassifies** new core skills (agent-browser, discord-explorer, …) as `IMPROVED`, because `fsh/skills.py` `SYSTEM_SKILL_NAMES` is the v1 list — Phase 5 task 6 (core vs installed).
4. [ ] **38 `chromium.launch` / `new_context(` calls** in v1 skill scripts (ADR-006) — Phase 4.
5. [ ] **Password login scripts** `login_x.py`, `login_reddit.py`, `login_medium.py` still present (ADR-005) — Phase 3/4. Still the only v1 login path, so they stay until session-bridge works.
6. [ ] **Stale docs**: `README.md`, `AGENTS.md` (Chroma, hypothesis-miner, password login, `vector-search`/`rag-search`), `commands/claude/finsocnet.md` — Phase 8.
7. [ ] **v1 CLI commands to remove**: `search` (vector), `rag`, `view`, `list` (hypotheses) — Phase 8 (07 §1).
8. [x] **`.gitignore`** ignores all of `data/` except `.gitkeep`. Files already tracked under `data/` (channels, hypotheses, persons, reddit) stay tracked; untrack them with `git rm --cached` if you want them out of the repo.
9. [x] Spec paths for legacy files fixed: 08 Phase 2 task 4 and 00 §8 now point to `legacy/`.

### 2.1 Phase 0 — Foundation
- [x] `fsh/core/`: `config`, `db`, `output`, `ids`, `normalize`, `records`, `migrations`, `runs`, plus `content`, `fts`, `kb_cli`.
- [x] JSON Schemas: `content_record`, `card`, `query_card`, `decision`, `person`, `person_skill`, `eval_case` (`skill_review` comes with Phase 5).
- [x] `migrations/003_v2_schema.sql` + `003_v2_schema.py`.
- [x] `kb` admin and content commands (`init, migrate, backup, doctor [--repair-fts], stats, prune, run, lesson, feedback, source, content …`).
- [x] `pyproject.toml` deps + optional groups.
- [x] `.env.example` (00 §6), `.gitignore`.
- [x] `tests/`: v1 fixture DB generator, two transcript fixtures, migration, content, envelope, schema and normalization tests (30).
- [~] Migration 003 run on a **copy** of `data/knowledge.db` (result below); **the real DB is not migrated** until you approve.

Migration 003 on the copy of the real DB (2026-10-28): 9 persons, 19 sources (2 `needs_review`: `youtube:handle:lewiskelly8`, `x:user:x_trader`), 5636 contents (27 `new`, 5600 `metadata_only`, 9 `needs_review`: 3 books with non-md5 ids, 5 arXiv stubs, 1 X stub), 404 transcript/paragraph segments, 18 appearances, 15 aliases, `legacy_hypotheses` and `legacy_skills` kept. `kb doctor` OK. 57 foreign-key orphans exist in `legacy_hypotheses`/`legacy_skills` before the migration (their `user_id` holds person ids); they are left untouched and go away with the legacy tables in Phase 2.

Deviations to review: (a) the runner ignores FK violations in `legacy_*` tables because of those orphans; (b) a brand-new database gets no pre-migration backups; (c) `kb content claim` stored its claim in `contents.extra_json._claim` until migration `010` (01 §3.4) and has a `--reprocess` flag; (d) `kb content done` keeps `processing` while more segments remain, instead of resetting to `new`, so the claim survives between chunks.

### 2.2 Phase 1 — Knowledge core
- [x] Skill docs and references (see 1.2); statuses set to `ready`.
- [x] `fsh/core/vocab.py`, `cards.py`, `fts.py`; `kb vocab|card|citation|decision …`; the 344-term seed loads on `kb init`.
- [x] `--legacy` flag on `kb card commit` and `kb card validate` (relaxes only the quote check, only for contents without text).
- [x] `evals/transform` (10 cases), `evals/dedup` (15 cases), `evals/README.md`; `fsh eval prepare|score|run` for transform, dedup, attribution and search (search needs `evals/search/fixture_db.sql`, Phase 5).
- [x] Tests: grammar per kind, vocabulary (add/merge/lookup), quote check, candidate determinism, siblings, commit for every decision type, idempotent re-commit, CONFLICT and batch isolation, FTS triggers (insert, update, citation add/move, delete), merge/undo, legacy commit, eval scoring, CLI flow.
- [~] Acceptance: all 14 of 15 spec example cards validate (the 15th, E12, adds its own vocabulary term first). Initial eval run by the same agent that wrote the cases: transform validity 1.0 / recall 1.0 / precision 1.0, dedup accuracy 1.0 / wrong-merge 0.0 (not independent evidence; the user should review the golden cases). The `market-idea-miner` run on 3 legacy transcripts, the re-run without duplicates, and the 5 cited answers + 1 gap are done with the Phase 2 conversion on the migrated DB.

Deviations to review: (a) the tag-stuffing check also looks at `subject` (spec example E8 only passes that way); (b) `card.schema.json` allows an optional `citation.locator` (needed for legacy citations); (c) `kb card commit` exits 0 with per-item `status: error` entries and a warning per failed decision, instead of a non-zero exit; (d) `kb card candidates` also returns `siblings`.

### 2.3 Phase 2 — Persons and legacy conversion
- [x] Skill docs; the v1 `match_person.py` is removed (`kb person candidates` replaces it).
- [x] `fsh/core/persons.py`, `person_skills.py`; `kb person|skill …`.
- [x] The real `data/knowledge.db` is migrated to v2 (backup: `data/backups/knowledge-20261028T034532Z-pre-003.db`); vocabulary seed (344 terms) plus 7 terms added during the conversion.
- [x] Legacy conversion: 58 cards (66 hypotheses: 46 converted, 11 duplicates, 9 not converted), 9 rulebooks in `person_skills`; `specs/improvements/legacy-conversion.md`. `fsh strategy <name>` now reads `person_skills`.
- [ ] **Waiting on you:** approve the comparison (lost rules, hypotheses that the source does not support), then delete `legacy/person-skills/`, `legacy/meta-skills/`, `legacy/scripts/` and apply migration `004_drop_legacy.sql` (not written yet; it needs your OK first).
- [x] `evals/attribution` (12 cases); agent accuracy 1.0 on the set (author-scored, not independent).

Deviation to review: the spec asks for a card for every legacy rule, "with a legacy citation if needed". Where the stored source text contradicts or does not contain the rule, I created no card, because a citation would attribute an unsupported claim to a real person. Details and the list of dropped rules are in the conversion document. The two arXiv stub cards (11, 12) use `--legacy` and are stored with `quote_verified = 0`.

### 2.4 Phase 3 — Agent browser and session bridge

> Replaced by the login window (FSH-05) and then by the import and the Firefox of fsh (`04-sessions-browser.md`, ADR-010 and ADR-011, FSH-19). The list is the record of what was built.

- [x] `config/platforms.yaml`, `config/budgets.yaml` (both removed since; now `config/sources.yaml`).
- [x] `fsh/core/browser.py`, `browser_proc.py`, `budgets.py`, `sessions/{formats, bundle, import_remote, export_local, probes}.py`.
- [x] `agent_browser.py start|stop|status|open|vnc`, `session_bridge.py keygen|import|status|verify|reapply|purge`, local `fsh session init-local|export|push`.
- [x] Spike table (04 §9): method A verified on Linux; macOS, Windows, cookie names per platform and Discord/Telegram keys are **not verified** (need your machine and accounts).
- [x] Acceptance in tests: fixture `cookies.txt` + Cookie-Editor JSON + storage_state + HAR + Firefox DB imported; cookies present in a real headless Chromium (count per domain via CDP); `stop && start` then `reapply` restores them; secret-leak test (stdout, stderr, logs, DB file, `data/work`, `store.age`) passes; logged-out/checkpoint pages raise exit 3; an exhausted budget raises exit 4 with `retry_after_sec`.
- [ ] **Needs you:** real export on your machine -> `push` -> `verify --all` shows `logged_in` for your platforms; SPEC §9 Q1 (banking denylist) and Q4 (no UA spoofing; implemented as specified: no override).
- [ ] Removal of `login_x.py`, `login_reddit.py`, `login_medium.py` happens in Phase 4 together with the adapters that replace them (they are still the only v1 login path).

Notes: `session_bridge.py keygen` was run once while testing and created `~/.config/finsocnet/age_identity.txt` on this machine (chmod 600); reuse or delete it. Chrome hangs on the first cookie operation when no desktop keyring exists, so the agent browser passes `--password-store=basic --use-mock-keychain` on Linux.

### 2.5 Phase 4 — P1 platform skills
- [x] `fsh/core/platform.py` (adapter contract, standard CLI: `--ingest`, `--enqueue`, `--save-cursor`, `known`, session guard), `http.py` (budgeted client), `segments.py`, `legacy.py`.
- [x] Adapters in `fsh/adapters/` (the skill scripts are thin wrappers; deviation from the spec's "adapter inside the script"): `youtube, web_search, web, google, document, annas, papers, reddit, x, medium, substack, podcast` and `core/transcribe.py`.
- [x] Old script names kept as wrappers (`core/legacy.py`); the password-login scripts `login_x/reddit/medium.py` and `session_manager.py` are deleted (ADR-005). `grep -rn "chromium.launch\|new_context(\|launch_persistent_context" skills finsocnet` -> 0 matches outside `core/browser*`.
- [x] Fixture tests for every supported subcommand; ContentRecords validate. Real recordings for hackernews, stackexchange, bluesky, github, openalex, itunes + podcast feed, rss, telegram preview, substack, sec; hand-written fixtures (documented shape, not recorded) for reddit, x, google, medium, annas, and every session-gated platform.
- [~] **Not done:** the "live smoke test with your sessions" and `fetch --ingest -> market-idea-miner` end-to-end per skill. Plain HTTP to reddit.com, stocktwits.com and medium.com feeds was refused from this network, so those adapters rely on the agent browser and were not run against the real sites.

### 2.6 Phase 5 — Explore, self-improve, eval, skill installer
- [x] `core/queue.py` and `kb queue|gap|history`, `kb feedback`; `fsh explore add|show`, `fsh persons review`, `fsh feedback`; URL dispatch rules (`core/dispatch.py`, 06 §1.3).
- [x] `evals/search/fixture_db.sql` (68 fictional cards) and `eval prepare|score` for transform, dedup, search and attribution; `kb ... --since 7d` accepted.
- [x] Skill installer: `core/skill_install.py` (B1-B6, H1-H8, M1-M4 scanner, safe archive extraction, review verification, lock file, update/remove/outdated), `skill_installer.py`, `skill_review.schema.json`, `config/skills.lock.json`, `fsh/skills.py` core/installed split, 18 offline tests (no staged file is ever passed to a subprocess; test-enforced).
- [x] Eval sets at the 06 §3.1 minimums: transform 30, dedup 40, search 30, attribution 15. Baseline outputs `evals/baseline/2026-10-28/`, scores `specs/improvements/eval-2026-10-28/`: transform 1.0/1.0/1.0, dedup 1.0 (wrong-merge 0.0), attribution 1.0, search recall@10 0.956 (4 misses kept, not tuned away). The author of the cases also wrote the outputs, so this is a regression baseline, not independent evidence.
- [x] **Demonstrated on the real database (2026-10-28):**
  - Gap loop: search on pairs trading found only generic stop cards (run 28) -> `gap add` (gap 1) -> queue item from the gap -> StackExchange search and 3 fetches (run 29) -> 9 cards, 4 new vocabulary terms -> the re-run query ranks them (run 30) -> gap `filled` by cards 59-67.
  - 10 explore steps (runs 37-46) from 6 seeds (3 queries, a tag URL, 2 platform queries): 19 queue items, 18 done, 1 deferred for a day (Anna's Archive check, exit 3 handled as the rules say), none left `in_progress`; 16 pages/threads/papers fetched, 5 mined (22 cards in total). Search results were reviewed and the weak ones not enqueued, with the reason on the item.
  - Defects found by the run and fixed: web-search backend error returned INTERNAL (now RATE_LIMITED), StackExchange `list` ignored tag URLs and dispatch classified them as `fetch`, browser navigation errors returned INTERNAL.
  - Self-improver run 47: sweep of 30 decisions, agreement 0.80 (< 0.85), 4 reversible link fixes (new `kb card link|unlink`), 3 decisions overturned, 1 branch proposal `self-improve/20261028-commit-status-and-related-links` with before/after table in its `specs/improvements/` file. Not merged.

### 2.7 Phase 6 — P2 platform skills
- [x] `stackexchange, rss, forum (discourse/xenforo/generic), telegram (public), discord (user/bot), tradingview, facebook, sec, research, github, bluesky`.
- Discord and Facebook ship with the ToS warnings; enabling them for real use waits for your answer to SPEC §9 Q2.

### 2.8 Phase 7 — P3 platform skills
- [x] `hackernews, stocktwits, tiktok, instagram, threads, seekingalpha, linkedin`.

### 2.9 Phase 8 — Harness integration and docs
- [x] `commands/*.md` (15 slash commands, single source) rendered by `fsh install <harness|all> [--uninstall]`: Claude Code commands + skill symlinks, OMP/Pi extension (generated TypeScript), Hermes/Codex/OpenClaw/shared bridge skill + symlinks; manifest in `~/.config/finsocnet/installed.json`; tested in a temp home (idempotent, uninstall leaves nothing).
- [~] **Not tested** against a real Claude Code / OMP / Pi / Hermes / Codex / OpenClaw installation (none available here); path conventions follow the spec.
- [x] `fsh tui` on v2 data (stats, card search, persons with rulebooks, gaps and queue, sessions; tested headless with Textual's pilot).
- [x] `AGENTS.md`, `README.md`, `.env.example` rewritten for v2; `install.sh` gets `--local`.
- [x] Removed: v1 CLI commands (`search`, `rag`, `view`, `list`, `creators`, `contents`, `explore <platform>`, `migrate`), `finsocnet/db.py`, the v1 script-name wrappers and `core/legacy.py`.
- [x] Final acceptance as tests (`tests/unit/test_repo_invariants.py`).

### 2.9b Phase 9 — Semantic search, open exploration, images, REA, skill builder, UI (requested 2026-10-28)

- [x] **ADR-009** (embeddings in SQLite, English only) replaces the embedding part of ADR-001; `AGENTS.md`, `specs/README.md` §3–§4 and the invariants updated (still no Chroma/faiss/torch).
- [x] Default model chosen from MTEB results: `snowflake/snowflake-arctic-embed-m` via fastembed (ONNX, CPU). Real run: 87 cards, 9 persons, 44 rulebook sections, 780 segments embedded; search eval recall@10 lexical 0.956 → hybrid 0.978.
- [x] Default model since FSH-03: `BAAI/bge-small-en-v1.5` (384 dims, 0.07 GB, MIT); recall@10 of the hybrid search stays 0.978. Migration `008`: `embeddings.seq`, `vector_log`, `common_words`.
- [x] **Translator skill**: the agent detects languages and translates (no heuristics in scripts). Real pass: 22 sources + 13 contents decided, 5,642 contents set, 2 segments translated.
- [x] `kb search` (cards, contents, persons, rulebooks; filters; modes) and `kb card search --mode`.
- [x] **Visited tracking** `seen_items`, `--new-only`, `kb seen`; **no topic limit** in explorers; discovery recipe in `source-explorer`.
- [x] **Person images**: schema, downloader, `kb person avatar`, avatar_url from 14+ platforms. Real run: 5 of 9 persons now have a real avatar file (YouTube channels linked to the person). Not possible without a session: `mark-minervini`, `peter-brandt` (X, exit 3). Not attached on purpose: `mike-bellafiore` (the linked channel is the company's), `tim-furey` (no own source).
- [x] **reverse-anything** (REA, static only) with a stub-based test suite and two live checks (`/bin/ls`, a SQLite file).
- [x] **platform-skill-builder** with recipe adapter, probe, check, scaffold; live demo on `simonwillison.net` (Atom feed + page); `lobste.rs` correctly reported as `blocked` by robots.txt.
- [x] **`--ui`** terminal view; **web `/search`**, `/api/search|embed|media`, avatars; `tsc`, `eslint` (new files), `next build` green; screenshots checked.
- [x] Docs moved: design docs live in `specs/` (`specs/README.md` is the former `SPEC.md`); `docs/` is the platform documentation; root `README.md` rewritten with a cover image and a terminal demo GIF.
- [~] Found while doing this: the YouTube adapter treated channel ids as handles (fixed, tested); the web-search backend errors mapped to INTERNAL (fixed); migration 005 had to be applied to the real database (done, backup in `data/backups/`).
- [ ] **Data problems from v1 that cannot be fixed from here:** three `persons.verified_records` / `bio` strings lost their `$` amounts in the v1 database ("~,100 to over 0 million"); the v1 `avatar_url` values for 8 persons are guessed URLs that return 404 (real avatars were fetched from the linked channels instead). Please correct the figures by hand from the source.

## 2.10 Final acceptance checklist (08-phases.md)

| Item | State |
|---|---|
| SQLite only, no vector stack | [x] test + grep |
| No LLM SDK in scripts | [x] test |
| Every active card validates; quotes found except `quote_verified = 0` | [x] 58/58 valid, 2 unverified legacy cards (11, 12) |
| Every card insert/merge has a `dedup_decisions` row | [x] 58 decisions |
| Nothing ignored (no code path deletes contents; caps warn; all session domains imported) | [x] |
| Person-centric (citations carry person/handle and role; review queue works) | [x] |
| No person skill folders in `skills/` | [x] test |
| Session bridge: no credentials in `.env`, secret-leak test, re-export protocol | [x]; real export/import with your browser pending |
| Agent browser: no launch in skills, budgets and checkpoints enforced | [x] |
| Explore -> gap -> fill loop demonstrated | [x] gap 1, runs 28-30 |
| Self-improver proposals only as branches with eval reports | [x] run 47, branch not merged |
| Rulebooks timestamp-free, citations keep locators | [x] validator-enforced |
| agentskills.io: valid frontmatter, description <= 1024, referenced scripts exist | [x] test |
| Skill installs: every folder is core or locked (hashes match or `locally_modified`) | [x] test + installer tests |
| Docs describe v2 only | [x] test |

### 2.9d One list of sources (issue 12, ADR-007)

- [x] `config/sources.yaml` with 10 open sources, 17 sites with a warning and one invented site for the tests; `config/budgets.yaml` and yt-dlp removed.
- [x] One client for plain requests with shared limits, robots.txt and public addresses only; `SRC-R1` to `SRC-R6` (04 §7).
- [x] `fsh site`, `fsh read`; `SIT-R1` to `SIT-R5` (04 §8). Tests, Lean and TLA+ in `logic.json`.
- [ ] No site with a warning was opened, and no reader was tried against its real source with the new client.
- [~] Reading a site that is on: the import, the Firefox, the guard and the tools are there and tested on an invented site (FSH-19, 04); an agent gets them in a locked session (FSH-27, 04 §9).
- [~] Nine pages of steps, `fsh site learn`, `LAY-R1` to `LAY-R3` and `GAT-R5` (FSH-20, 04 §10, issue 37). arXiv, Hacker News and Bluesky are tested on one real page each. YouTube, Reddit, Substack, X, LinkedIn and Facebook are drafts from guesses: no request has gone to them, and the first run is the owner's.
- [x] Books at Crossref and Open Library and a person's record at Wikidata by its number; arXiv papers from `arxiv.org`; PDF, EPUB, DOCX and HTML files in a process of their own with limits, by pypdf, lxml and python-docx (05 §3.12, §3.13, issue 30).
- [x] Only the owner takes away what ties a person, and `kb backup --to` replaces no file: `PPL-R10` (03 §5.2, issue 29).
- [x] An agent makes no own record for somebody whom the data tie to a known person, whatever command it takes; the owner does, after they have seen the ties: `PPL-R11` (03 §5.2, issue 33).
- [x] What the owner takes back is gone whole, also when a handle, a name, a source or a text has changed since; a forgotten person stays forgotten in `review decide --as new --record`, too; `person upsert` of somebody new stays below 100 ms at size L (03 §5.2, issue 38).
- [x] Feeds, podcasts, Hacker News, Bluesky, Stack Exchange and GitHub list only what is new; `SRC-R7`, `SRC-R8` (04 §7, 05 §1.2). No search for podcasts or on Bluesky, no `git clone`; speech to text is the extra `audio` (issue 31).

### 2.9g The import and the browser that reads (issue 35)

- [x] `fsh site import` from a file or a paste, only by the user (`IMP-R1` to `IMP-R4`); migration `016`.
- [x] `fsh browser install|doctor`: the Firefox of Playwright 1.66.1; the installed Chrome, the login window and their setup script removed (`SES-R3`, `SES-R4`).
- [x] The guard, the clicks and the eight tools, on an invented site with 60 clicks and 14 places for an order (`SES-R5`, `BRW-R1` to `BRW-R6`, `DMN-R5`). TLA+ model of the folder of a site with recorded runs of the real code.
- [ ] No real site with a warning was opened and no real login was imported.
- [ ] macOS and Windows: the browser says that it runs on Linux only.

### 2.9j The locked session (issue 36)

- [x] `fsh agent read|cards|run|check|use|sessions`; migration `019`; `AGT-R1` to `AGT-R6` with planted faults (04 §9, ADR-015).
- [x] The lock on what the browser has read, for every command, `fsh query`, the terminal view and the helper process.
- [x] Claude Code, Codex, Pi and OMP pass the check in the versions named in PR 41.
- [ ] OpenClaw and Hermes were not installed: their switches are written down and not checked.
- [ ] No session with a real model, and none on a real site.

### 2.9e Leases (issue 14)

- [x] Migration `010`; `queue next` and `content claim` hand out leases of 30 minutes that every write of the run renews; `--lease` on `queue update`, `content done`, `content fail` (01 §3.4).
- [x] `QUE-R1` to `QUE-R5`: tests with two processes and with workers ended by `kill -9`, TLA+ and recorded runs in `logic.json`.
- [ ] Not tried with real agents side by side yet.

### 2.9f Who is meant (issue 18)

- [x] Migration `011`; one matcher for the database and the score; `kb person match`, `fsh review list|decide --type person`; mentions stated as data stored by the readers (03 §5).
- [x] `PPL-R1` to `PPL-R3` in `logic.json`, with two processes at once and a real pseudo-terminal.
- [x] `fsh eval prepare|score people`; the OpenAlex author id is right for 480 of 500 (96.0 %) and therefore a hint.
- [x] Both sets reviewed by separate agents and scored on 2026-12-26 (`evals/README.md`).
- [x] FSH-23 (issue 20) repairs the review: an agent settles only `new`, everything else is a proposal for the owner (03 §5.2, ADR-014; `PPL-R4` to `PPL-R9`).
- [x] The three sets reviewed again on 2026-12-27 (`evals/README.md`): 171 `new` take effect, 0 wrong; 0 links by agents.
- [ ] Two numbers miss their target: links by themselves on set B (0 of 0), and true persons found on set A (67 of 110), because the page leaves a guess to the owner.
- [x] `fsh review --type sample`: with the samples of issue 51 (2.9n).

### 2.9g Merge, undo, forget (issue 22)

- [x] Migration `012`; `fsh person merge|merges`, `--undo`; `fsh forget` (ADR-012, 01 §3.5, §3.6, 03 §5.4).
- [x] `MRG-R1` to `MRG-R5` and `FGT-R1` in `logic.json`; Lean proofs of `MRG-R2` and `MRG-R4` with shared cases.

### 2.9h Support and contradictions (issue 23)

- [x] Migration `013`; `support` on every card, `card get --as-of|--why`, `card quote`, decision `disputes`, `fsh review --type contradiction` (ADR-013, 01 §3.7, 03 §3.6).
- [x] `CNF-R1` to `CNF-R6` in `logic.json`; Lean proofs of `CNF-R1` to `CNF-R3` with shared cases; all nine moves of a contradiction, and two processes at once.
- [x] The search over everything (`fsh search`) and the dashboard show the support (2.9k).

### 2.9i Graph and timeline (issue 24)

- [x] `fsh graph <node>` and `fsh timeline <node>`, both reads and the same with and without the helper process; no table, indexes in migration `013` (03 §4.3).
- [x] Compared with a second, slow way to work out all edges, over random histories of quotes, merges, links and decisions (`tests/integration/test_graph.py`).
- [x] Two steps in 100 ms at size L, the busiest card, person and term too (`bench/scale.py --size L --check graph`); `total` is exact up to 5,000 (issue 27).
- [x] The dashboard shows both: Graph, and the support month by month on Card (2.9k).

### 2.9k Dashboard (issues 42 and 43)

- [x] `fsh dashboard`: the server, the link and the key, Overview, Search, Card and People on the real store; the old web app is gone (ADR-016, 15 §2).
- [x] `DSH-R1` to `DSH-R7` in `logic.json`, each with its check on the real code and a planted fault.
- [x] Graph, Sources and Review on the real store; the owner confirms the answers of the page with `fsh persons review --answers` (issue 43, C15 in 15 §2.1).
- [x] `DSH-R8` to `DSH-R11` in `logic.json`, each with its check on the real code and a planted fault.
- [x] Improvement, "Cards to check" and the line about right cards on the Overview show the numbers of `fsh improve status` and the cards of a sample (issue 51).

### 2.9l Skills for using and for developing (issue 47)

- [x] `skills/` holds the skills for using fsh; the four for developing it stand apart and are listed in `AGENTS.md`; the package and `fsh install` take the first folder only (`SKL-1` to `SKL-3`, `SKL-5`).
- [x] `INSTALL.md`: install, check, upgrade, remove, and a text for an agent; a test runs its commands of fsh in an empty home (`SKL-4`).
- [x] The scan of a skill of somebody else finds the skills of fsh in both places (`SKL-6`). `fsh install` repairs its own links of an older version and changes nothing that it did not make (`SKL-7`).
- [ ] `fsh install` with a real agent program (the tests look at the folders, no program was started).

### 2.9m Six skills, versions, and the lock for every text (issues 49, 58, 60)

- [x] A card shows the strongest evidence among its live quotes, whichever text was read first (`CNF-R7`).
- [x] The container says in its log what its start makes.
- [x] Six skills take the place of about fifty; `fsh install` copies them; the installer for skills of others and `fsh tui` are gone (ADR-018, 07 §2). What a repaired link was in `SKL-7` is a copy now, and `SKL-6` is held by `VER-R1`.
- [x] Migration `020`; the pages of the sessions have versions, every new quote and answer names its version, and only the owner activates one (`SKL-R8`, `SKL-R9`, `VER-R1`, 04 §9.1).
- [x] No command tells an agent outside a session a word of a stored text, or answers by one, on both databases (`LCK-R1`, `LCK-R2`, 04 §9).
- [x] `fsh agent people`: a locked session proposes an answer to the questions about people.
- [x] `fsh skill gate`: a changed version of `fsh-cards` or `fsh-people` counts only when it repairs a marked mistake and is not worse on the open and the hidden cases (`GAT-R2` to `GAT-R4`, `GAT-R6` to `GAT-R10`, `CAS-R1`, `CAS-R2`; migration `021`; issue 50, 06 §2.4). `GAT-R1` is not built.
- [ ] The gate has not run with a real model or real hidden cases: its tests use invented ones.
- [ ] No session with a real model has followed the six skills.

### 2.9n Samples, stop, take-back, pauses (issue 51)

- [x] Migration `022`; `fsh improve status|next|judge|resume|take-back`, `fsh review decide --type sample --answers` (06 §2.5, 15 §2.2).
- [x] `DRF-R1` to `DRF-R3`, `SMP-R1` to `SMP-R3` and `DSH-R12` in `logic.json`, each with its check on the real code and a planted fault.
- [x] `fsh agent run` judges, writes cards, learns a site again and reads, and settles people, in turn; it passes over what is paused.
- [ ] No session with a real model has judged a card: the tests use invented programs.

### 2.9c People first (specs/16)

- [x] Migration 006: `persons.profession`, `affiliation`, `domains`, `homepage`, `relevance`, `external_ids`; `person.schema.json`, `kb person upsert|get|list --profession`; web persons page shows and filters by profession; test.
- [x] Skill `people-discoverer`; `person-matcher` and `source-explorer` updated (people first; any profession, not only traders).
- [x] `list --catalog` (whole source discovered as metadata-only contents); YouTube long videos, shorts and streams.
- [x] Migration 007 `person_links`; `kb person link add|list`; skill `person-profiler` (agent-driven matching with evidence, no scraper script); web profile tab shows facts and links; dashboard and persons list show avatars.
- [x] Skill `person-explorer` + `explore add <url> --person` + `:explore-person`: start from one profile URL, the agent discovers and completes the person (test).
- [ ] Next step: scholar databases (Google Scholar, SSRN authors, RePEc, ORCID) as author-centred access (`kb person works`, `scholar` platform skill); see specs/16 §5.

---

## 3. Waiting on you

| # | What | Why it waits |
|---|---|---|
| 1 | Approve `specs/improvements/legacy-conversion.md` (rules dropped because no stored source supports them), then delete `legacy/person-skills/`, `legacy/meta-skills/`, `legacy/scripts/`; migration `004_drop_legacy.sql` (drops the `legacy_*` tables except `legacy_id_map`) is **not written yet** (deliberately: it drops data, so it waits for your yes) | destructive; the spec requires your approval |
| 2 | SPEC §9 Q1 cookie import | closed: no cookie is imported any more (ADR-010) |
| 3 | SPEC §9 Q2 ToS risk for Discord, Facebook, LinkedIn, Instagram | closed: off until you turn one on under its warning (ADR-007) |
| 4 | Q3 private-group members as `private_source`, Q4 no UA spoofing (implemented), Q5 English cards with source-language quotes (implemented), Q6 model pinning (not pinned), Q7 bulk ingest of books (supported, not exercised) | defaults were used |
| 5 | The browser on your computer: `fsh browser install`, then `fsh browser doctor`; a library that it names is installed by you | only the owner says yes to a browser, and only they have admin rights |
| 6 | Review the golden evaluation sets (now at the minimums) and the self-improver branch `self-improve/20261028-commit-status-and-related-links` (merge or reject); the numbers in this file were produced by the same agent that wrote the cases | independent review |
| 7 | Try `fsh install <your harness>` | no harness available here |
