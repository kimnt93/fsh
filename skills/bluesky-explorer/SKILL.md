---
name: bluesky-explorer
description: Explore Bluesky (fintwit traders who moved from X) — profiles, author feeds, and full threads via the public AT Protocol AppView — and store posts as fsh content. Use for bsky.app links, Bluesky handles, "what does <trader> post on Bluesky".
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

# Bluesky Explorer

Public API, no login for profiles, feeds and threads. There is no search: find the handle with your own web search.

## When to use

- bsky.app profile/post URLs, Bluesky handles.

## Before you start

- None.

## Commands

```bash
S=.agents/skills/bluesky-explorer/scripts/bluesky.py
uv run $S profile <handle> [--ingest]
uv run $S list <handle> [--limit 100] [--save-cursor] [--enqueue]
uv run $S fetch <post url|at uri> [--ingest]
```

| Command | Returns |
|---|---|
| `search` | `LOGIN_REQUIRED` (exit 3), nothing is sent: Bluesky shows it only to accounts that are logged in |
| `profile <handle>` | profile |
| `list <handle>` | the author's posts. One that carries an older date than posts already taken is not seen as new |
| `fetch <post url|at uri>` | author self-thread + replies (cap 100) |

Common flags (specs/00-conventions.md §3): `--ingest --run R` stores the record (writes require a run id); `--enqueue --run R` adds unseen items to the explore queue; `--save-cursor` together with `--enqueue` or `--catalog` keeps how far this source was taken: the next `list` brings only what is new, and what `--limit` cut off comes then too; `--cursor C` only turns pages and moves nothing (`docs/exploring.md`). Output is always the JSON envelope `{ok, command, data, warnings, meta}`.

## Procedure

1. `uv run fsh kb run start --skill bluesky-explorer --goal "<goal>" --harness <h> --model <m>` → `R`. If a parent skill (source-explorer, knowledge-search) already started a run, reuse its `R`.
2. profile → person-matcher → list → fetch → market-idea-miner.
3. Read `warnings` in every envelope (`truncated`, `cap_reached`, `partial`) and pass them on to the user or the queue item; nothing is dropped silently.
4. `uv run fsh kb run end --run R --outcome success|partial|failed --stats '{…}'` when you started the run.

## Stored as

| Field | Value |
|---|---|
| content id | `bluesky:<did>:<rkey>` |
| source id | `bluesky:user:<handle>` |
| segments | `post`/`reply {uri}` |

## Errors

| Exit · code | Do |
|---|---|
| 2 `USAGE` / `RUN_REQUIRED` / `UNSUPPORTED` | fix the call; writes need `--run R` |
| 4 `RATE_LIMITED` / `BUDGET_EXHAUSTED` | stop this platform; queue item → `deferred` with `retry_after_sec` |
| 5 `NOT_FOUND` / `GONE` | queue item → `failed`; already stored content stays (status `gone`) |
| 1 `INTERNAL` | `kb lesson add --skill bluesky-explorer --kind script_bug …` with the error, then report |

## References

- `references/platform_notes.md` — endpoints, selectors and open items to verify; record platform changes here.
