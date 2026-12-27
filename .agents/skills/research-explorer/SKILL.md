---
name: research-explorer
description: Search academic and practitioner research on any topic beyond arXiv — OpenAlex and Semantic Scholar (keyless APIs), SSRN and NBER working papers — read abstracts and authors, find open-access PDFs and ingest them with document-reader as fsh content; find the record of a book by title, author, ISBN or DOI (Crossref, Open Library). Use for SSRN/NBER/DOI links, books and ISBNs, "is there research on …", academic evidence for a trading claim, author lookups.
license: MIT
compatibility: fsh repository with httpx.
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P2"
  status: ready
  phase: "6"
  spec: specs/05-platform-skills.md
---

# Research Explorer (SSRN, NBER, OpenAlex, Semantic Scholar)

Complements paper-code-explorer (arXiv + code). Papers that test a claim give `backtested` evidence.

## When to use

- DOIs, SSRN/NBER links, evidence for a claim, finance researchers.

## Before you start

- Nothing.

## Commands

```bash
S=.agents/skills/research-explorer/scripts/research.py
uv run $S search "<query>" [--source openalex|s2] [--year-from Y] [--limit 25]
uv run $S profile <author id|name> [--ingest]
uv run $S fetch <doi|ssrn url|openalex id> [--pdf] [--ingest]
uv run fsh read crossref search "<title or author>" [--author A] [--since D] [--limit 20]   # books only
uv run fsh read openlibrary fetch <ISBN | openlibrary.org/books/OL…M> [--ingest]
uv run fsh read crossref fetch <DOI of a book> [--ingest]
```

| Command | Returns |
|---|---|
| `search "<query>"` | papers |
| `profile <author id|name>` | author works and topics |
| `fetch <doi|ssrn url|openalex id>` | metadata + abstract; `--pdf` ingests open-access full text |
| `fsh read crossref …`, `fsh read openlibrary …` | the record of a book (title, authors, publisher, year, ISBN), never its text. `extra.wikidata` gives the Wikidata number of an author where Open Library knows it |

Common flags (specs/00-conventions.md §3): `--ingest --run R` stores the record (writes require a run id); `--enqueue --run R` adds unseen items to the explore queue; `--save-cursor` only stores the `next_cursor` of the answer with the source: the next `list` begins at the top again, and to go on you pass that `next_cursor` with `--cursor C`. By itself `list` goes on only for feeds, podcasts, Hacker News, Bluesky, Stack Exchange and GitHub (`docs/exploring.md`). Output is always the JSON envelope `{ok, command, data, warnings, meta}`.

## Procedure

1. `uv run fsh kb run start --skill research-explorer --goal "<goal>" --harness <h> --model <m>` → `R`. If a parent skill (source-explorer, knowledge-search) already started a run, reuse its `R`.
2. Evidence for a gap or claim: `search` → choose → `fetch --pdf --ingest --run R` → market-idea-miner. Mine the **full text** (PDF/HTML): an abstract alone is for triage; if only the abstract is available, say so and mark cards `evidence_level: claimed` with a note. For an author: `profile` (OpenAlex id → `external_ids`, topics and works count are the evidence), then their papers one by one (`docs/agent-guide.md`, playbook §4).
3. Read `warnings` in every envelope (`truncated`, `cap_reached`, `partial`) and pass them on to the user or the queue item; nothing is dropped silently.
4. `uv run fsh kb run end --run R --outcome success|partial|failed --stats '{…}'` when you started the run.

## Stored as

| Field | Value |
|---|---|
| content id | `paper:doi:<doi>`, `paper:openalex:<W…>`, `paper:ssrn:<abstract_id>`; arXiv papers keep `arxiv:<id>`; books `book:isbn:<13 digits>`, `book:doi:<doi>`, `book:ol:<OL…M>` |
| content_type | `paper`; `book` without segments (`metadata_only`): nothing in a record is a quote from the book |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` / `UNSUPPORTED` | fix the call; writes need `--run R` |
| 3 `LOGIN_REQUIRED` / `CHECKPOINT` | the site does not show this to fsh: leave it, queue item → `skipped`, and say what was not readable |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec`. Semantic Scholar often says so without a key: search at OpenAlex (`--provider openalex`, the default) |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 1 `INTERNAL` | `kb lesson add --skill research-explorer --kind script_bug …` with the error, then report |

## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
