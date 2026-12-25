---
name: annas-archive-explorer
description: Search Anna's Archive for books, textbooks and papers on any topic (finance examples such as Market Wizards, Reminiscences, quant textbooks), read book details and mirrors by MD5, and download a chosen edition for document-reader to ingest. Use for "find the book …", "books by <trader>", a book cited by a trader, or target_kind=book queue items.
license: MIT
compatibility: fsh repository; agent-browser for DDoS-Guard pages.
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P1"
  status: ready
  phase: "4"
  spec: specs/05-platform-skills.md
---

# Anna's Archive Explorer

Search and metadata are always allowed; downloads happen only on an explicit `download` call. Downloading copyrighted books may be illegal where the user lives — mention this when the user asks to download.

## When to use

- A book title/author, a book mentioned in content, `target_kind=book`.

## Before you start

- Agent browser running when mirrors show DDoS-Guard.

## Commands

```bash
S=.agents/skills/annas-archive-explorer/scripts/annas.py
uv run $S search "<title or author>" [--ext pdf|epub] [--lang en|vi] [--limit 20]
uv run $S fetch <md5> [--ingest]
uv run $S download <md5> [--mirror N]
```

| Command | Returns |
|---|---|
| `search "<title or author>"` | ItemRef[] with `id = book:<md5>` |
| `fetch <md5>` | metadata_only content: title, author, year, description, mirrors |
| `download <md5>` | file in `data/books/<md5>.<ext>`, then run `document-reader fetch` on it |

Common flags (specs/00-conventions.md §3): `--ingest --run R` stores the record (writes require a run id); `--enqueue --run R` adds unseen items to the explore queue; `--save-cursor` stores the paging position in `sources.cursor_json` so the next `list` continues where it stopped; `--cursor C` overrides it. Output is always the JSON envelope `{ok, command, data, warnings, meta}`.

## Procedure

1. `uv run fsh kb run start --skill annas-archive-explorer --goal "<goal>" --harness <h> --model <m>` → `R`. If a parent skill (source-explorer, knowledge-search) already started a run, reuse its `R`.
2. `search` → pick the best edition (language, format, completeness) → `fetch --ingest` → `download` → `document-reader fetch data/books/<md5>.<ext> --ingest --run R` → market-idea-miner (8000-char chunks).
2b. **Full text or no cards.** Metadata (title, author, blurb) creates no card. If the download is blocked (DDoS-Guard/CHECKPOINT) or the format cannot be read, say so in the report and queue the book; do not write a summary from memory as if it were the text. Chunks are mined in order (`content done --upto-seq`), each chunk mined or skipped with a reason. Link the book to its author as a person (`person-explorer`). Playbook: `source-explorer/references/playbooks.md` §3.
3. Read `warnings` in every envelope (`truncated`, `cap_reached`, `partial`) and pass them on to the user or the queue item; nothing is dropped silently.
4. `uv run fsh kb run end --run R --outcome success|partial|failed --stats '{…}'` when you started the run.

## Stored as

| Field | Value |
|---|---|
| content id | `book:<md5>` |
| content_type | `book` |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` / `UNSUPPORTED` | fix the call; writes need `--run R` |
| 3 `LOGIN_REQUIRED` / `CHECKPOINT` | follow session-bridge *exit code 3*; for optional sessions continue with public data and say what was not readable |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec` |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 7 `BROWSER_UNAVAILABLE` | `agent_browser.py start`, retry once |
| 1 `INTERNAL` | `kb lesson add --skill annas-archive-explorer --kind script_bug …` with the error, then report |

## Notes



## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
- `references/annas_archive_guide.md` — mirrors, search filters, download flow
