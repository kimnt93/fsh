---
name: web-reader
description: Read any open web page over plain HTTP and extract clean article text, tables and comments; discover a site's RSS feeds, outbound links, PDFs and embedded videos or caption tracks. Use for any open URL no specialised platform skill handles — blogs, personal trader sites, news, course pages — or to inspect a page for media. Not for pages that need a login or that their own scripts must build first.
license: MIT
compatibility: fsh repository, trafilatura.
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P1"
  status: ready
  phase: "4"
  spec: specs/05-platform-skills.md
---

# Web Reader

The fallback reader. Loads the page over plain HTTP, runs none of its scripts, extracts with trafilatura, and hands PDFs to `document-reader`.

## When to use

- Any URL without a dedicated platform skill (see source-explorer dispatch), but no site with a warning (`uv run fsh site list`): no plain request goes there.
- "Read this page", "what's on this site", "find the videos/feeds on this site".

## Before you start

- Nothing.

## Commands

```bash
S=.agents/skills/web-reader/scripts/web.py
uv run $S fetch <url> [--ingest]
uv run $S discover <url>
uv run fsh read page fetch <url> [--ingest]       # the same reader
```

| Command | Returns |
|---|---|
| `fetch <url>` | ContentRecord (paragraphs); PDFs delegated to document-reader |
| `discover <url>` | ItemRefs: RSS/Atom feeds, sitemap, outbound links, PDFs, embedded YouTube/Vimeo, `<video>`, `.vtt/.srt` tracks |
| `web.py discover <url>` | feeds, outbound links, embedded media, caption tracks and PDFs as ItemRefs |

Common flags (specs/00-conventions.md §3): `--ingest --run R` stores the record (writes require a run id); `--enqueue --run R` adds unseen items to the explore queue; `--save-cursor` stores the paging position in `sources.cursor_json` so the next `list` continues where it stopped; `--cursor C` overrides it. Output is always the JSON envelope `{ok, command, data, warnings, meta}`.

## Procedure

1. `uv run fsh kb run start --skill web-reader --goal "<goal>" --harness <h> --model <m>` → `R`. If a parent skill (source-explorer, knowledge-search) already started a run, reuse its `R`.
2. Unknown site: `discover` first → enqueue feeds (rss-explorer), audio files (audio-transcriber), PDFs (document-reader) → `fetch --ingest --run R` the page itself.
3. Short extraction (< 200 chars) → the DOM fallback runs automatically. A page without text of its own is refused (`UNSUPPORTED`): say that it was not readable.
4. Read `warnings` in every envelope (`truncated`, `cap_reached`, `partial`) and pass them on to the user or the queue item; nothing is dropped silently.
5. `uv run fsh kb run end --run R --outcome success|partial|failed --stats '{…}'` when you started the run.

## Stored as

| Field | Value |
|---|---|
| content id | `web:<sha1(canonical_url)[:16]>` |
| source id | `web:site:<host>` |
| content_type | `page` |
| segments | paragraphs `{para}`; tables as text; page comments as `comment` |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` / `UNSUPPORTED` | fix the call; writes need `--run R` |
| 2 `URL_REFUSED` | a site with a warning, a page that robots.txt closes, or no public address: leave it, queue item → `skipped`, and say why |
| 3 `LOGIN_REQUIRED` / `CHECKPOINT` | the site does not show this to fsh: leave it, queue item → `skipped`, and say what was not readable |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec` |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 1 `INTERNAL` | `kb lesson add --skill web-reader --kind script_bug …` with the error, then report |

## Notes

- Each host gets a request every 5 seconds and at most 200 a day (`docs/exploring.md`); the reader waits for its turn.
- Canonical URL removes tracking params (`utm_*`, `fbclid`, `gclid`, …) — see specs/00 §4.


## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
