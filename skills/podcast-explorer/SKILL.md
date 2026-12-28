---
name: podcast-explorer
description: Find and ingest podcasts on any topic (finance examples such as Chat With Traders, Market Wizards-style interviews, macro shows) — read a show by its feed or its Apple Podcasts page, list episodes, and get hosts, guests and transcripts from its Podcasting 2.0 tags, or a transcript from local Whisper. There is no search; find the show with your own web search. Use for podcast names, Apple Podcasts links, RSS feeds, "interviews with <trader>", or guest appearances.
license: MIT
compatibility: fsh repository, feedparser; audio-transcriber (extra `audio`) for episodes without a transcript.
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P1"
  status: ready
  phase: "4"
  spec: specs/05-platform-skills.md
---

# Podcast Explorer

Published transcript first, then Whisper. Hosts and guests that the feed names (`<podcast:person>`) stand in `extra.people`; names parsed from titles are hints only. `person-matcher` links with proof; the rest waits for the user.

## When to use

- Podcast shows, episodes, guest interviews.

## Before you start

- None.

## Commands

```bash
S=.agents/skills/podcast-explorer/scripts/podcast.py
uv run $S profile <feed url|apple url> [--ingest]
uv run $S list <feed url|apple url> [--limit 100] [--since D] [--save-cursor] [--enqueue]
uv run $S fetch "<feed url>#<episode id>" [--ingest]
```

| Command | Returns |
|---|---|
| `search` | `UNSUPPORTED`: the robots.txt of itunes.apple.com closes it (`Disallow: /search*`). Find the show with your own web search and give its feed, or its page at podcasts.apple.com (`…/id<number>`): Apple is asked for the feed of that number |
| `profile <feed url|apple url>` | show title, author, description, links |
| `list <feed url|apple url>` | episodes newest first |
| `fetch "<feed url>#<episode id>"` | the episode as `list` names it, with transcript segments when the feed has a transcript, else its notes and `extra.needs_audio` |

Common flags (specs/00-conventions.md §3): `--ingest --run R` stores the record (writes require a run id); `--enqueue --run R` adds unseen items to the explore queue; `--save-cursor` together with `--enqueue` or `--catalog` keeps how far this source was taken: the next `list` brings only what is new, and what `--limit` cut off comes then too; `--cursor C` only turns pages and moves nothing (`docs/exploring.md`). Output is always the JSON envelope `{ok, command, data, warnings, meta}`.

## Procedure

1. `uv run fsh kb run start --skill podcast-explorer --goal "<goal>" --harness <h> --model <m>` → `R`. If a parent skill (source-explorer, knowledge-search) already started a run, reuse its `R`.
2. Show: `profile --ingest` → `list --enqueue --save-cursor --run R`.
3. Episode: `fetch --ingest --run R` → person-matcher (`extra.people`; `extra.guests_hint` is only a hint) → market-idea-miner.
4. `extra.needs_audio`: the text is only the notes. `audio-transcriber` reads the recording at `extra.enclosure`; it needs the extra `audio`.
5. Read `warnings` in every envelope (`truncated`, `cap_reached`, `partial`) and pass them on to the user or the queue item; nothing is dropped silently.
6. `uv run fsh kb run end --run R --outcome success|partial|failed --stats '{…}'` when you started the run.

## Stored as

| Field | Value |
|---|---|
| content id | `podcast:<sha1(feed_url)[:12]>:<sha1(guid)[:12]>` |
| source id | `podcast:feed:<sha1(feed_url)[:12]>` |
| content_type | `episode` |
| segments | `transcript` windows `{start_sec,end_sec}` |
| extra | `people` (host, guest, as the feed says), `guests_hint`, `show`, `has_transcript`, `needs_audio`, `enclosure` |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` / `UNSUPPORTED` | fix the call; writes need `--run R` |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec` |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 1 `INTERNAL` | `kb lesson add --skill podcast-explorer --kind script_bug …` with the error, then report |

## Notes

- Spotify-exclusive shows are DRM-protected: record the source with `status='blocked'`.

## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
