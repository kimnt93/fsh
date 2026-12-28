---
name: paper-code-explorer
description: Search Hugging Face Papers and read arXiv papers (q-fin, stat.ML, cs.LG) by their number for papers on any topic with open-source code (quantitative finance and trading included), read abstracts and AI summaries, list trending papers, and download PDFs for document-reader. Use for arxiv.org links, "papers about market microstructure / momentum / RL trading", "is there code for this paper".
license: MIT
compatibility: fsh repository with uv.
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P1"
  status: ready
  phase: "4"
  spec: specs/05-platform-skills.md
---

# Paper & Code Explorer (arXiv)

Paper metadata and abstracts are stored as `metadata_only`; full text comes from `--pdf` → document-reader. Linked GitHub repos are enqueued for github-explorer.

## When to use

- arXiv ids/URLs, quant research topics, paper + code lookups.

## Before you start

- None.

## Commands

```bash
S=.agents/skills/paper-code-explorer/scripts/papers.py
uv run $S search "<query>" [--has-code] [--limit 20]
uv run $S fetch <arxiv id|url> [--pdf] [--ingest]
uv run $S trending [--limit 10] [--has-code]
```

| Command | Returns |
|---|---|
| `search "<query>"` | ItemRef[] `arxiv:<id>`, from Hugging Face; more papers: `research.py search` (OpenAlex) |
| `fetch <arxiv id|url>` | title, authors, day, category and abstract from the page of the paper; also old numbers (`math/0211159`). `--pdf` adds the command that reads the full text |
| `trending` | HF daily papers |

Common flags (specs/00-conventions.md §3): `--ingest --run R` stores the record (writes require a run id); `--enqueue --run R` adds unseen items to the explore queue; `--save-cursor` only stores the `next_cursor` of the answer with the source: the next `list` begins at the top again, and to go on you pass that `next_cursor` with `--cursor C`. By itself `list` goes on only for feeds, podcasts, Hacker News, Bluesky, Stack Exchange and GitHub (`docs/exploring.md`). Output is always the JSON envelope `{ok, command, data, warnings, meta}`.

## Procedure

1. `uv run fsh kb run start --skill paper-code-explorer --goal "<goal>" --harness <h> --model <m>` → `R`. If a parent skill (source-explorer, knowledge-search) already started a run, reuse its `R`.
2. `search` → choose → `fetch --pdf --ingest --run R` → market-idea-miner.
3. Repos in `links` → `kb queue add --target <repo url> --origin citation`.
4. Read `warnings` in every envelope (`truncated`, `cap_reached`, `partial`) and pass them on to the user or the queue item; nothing is dropped silently.
5. `uv run fsh kb run end --run R --outcome success|partial|failed --stats '{…}'` when you started the run.

## Stored as

| Field | Value |
|---|---|
| content id | `arxiv:<id>` (no version; version in `extra.version`) |
| content_type | `paper` |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` / `UNSUPPORTED` | fix the call; writes need `--run R`. "does not have the marks": arXiv changed its pages, `kb lesson add --kind platform_change` |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec` |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 1 `INTERNAL` | `kb lesson add --skill paper-code-explorer --kind script_bug …` with the error, then report |


## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
- `references/qfin_categories.md` — arXiv q-fin categories
