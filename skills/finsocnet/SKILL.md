---
name: finsocnet
description: Entry point to fsh, the financial social intelligence system — database stats, cited answers from trading knowledge, trader rulebooks and comparisons, exploration of new creators and sources across podcasts, feeds, open web pages, forums, Stack Exchange, Hacker News, Bluesky, GitHub, papers and documents, feedback, and self-improvement. Use for /finsocnet commands, when the user asks what fsh knows about a trading topic or trader, or how to use the system; it routes to the specialised skills.
license: MIT
compatibility: Requires the fsh repository (uv) on the host where the harness runs.
metadata:
  author: finsocnet
  version: "2.0.0"
  priority: "P2"
  status: ready
  phase: "8"
  spec: specs/07-harness-integration.md
---

# fsh

## Route the request

| User wants | Use |
|---|---|
| numbers: how much do we know | `/finsocnet` → `uv run fsh kb stats` |
| an answer about trading/finance | `knowledge-search` |
| a trader's strategy | `person-skills-explorer` (`uv run fsh strategy <name>`) |
| compare traders | `person-skills-explorer` compare procedure |
| a specific card | `uv run fsh kb card get <id> --citations --links` |
| who is this person | `person-matcher` |
| add / explore a creator, URL, book or topic | `fsh explore add <target>` then `source-explorer` |
| mine a stored item | `market-idea-miner` |
| to log in to a site | the user types `fsh site import <site>` in a terminal of their own; you cannot, and you never ask for a cookie (`docs/sessions.md`) |
| browser problems | `uv run fsh browser doctor` |
| improve the system, clean duplicates | `self-improver` |
| install / update / remove a skill from a link | `skill-installer` |
| report a wrong answer/card | `uv run fsh feedback <type> <id> -1 "<comment>"` |

## Slash commands

| Command | Behaviour |
|---|---|
| `/finsocnet` | stats summary: persons, sources, contents by status, cards, citations, top consensus cards, open gaps, queue |
| `/finsocnet:search <question>` | knowledge-search |
| `/finsocnet:card <id>` | card with citations (links with timestamps) and links |
| `/finsocnet:person <id or name>` | profile, aliases, appearances, stats |
| `/finsocnet:strategy <person> [category] [--rebuild]` | rulebook; `--rebuild` runs person-skill-synthesizer first |
| `/finsocnet:compare <a,b> <topic>` | side-by-side rules |
| `/finsocnet:explore <target>` | enqueue + one explore step for it |
| `/finsocnet:explore-step` | one source-explorer step (for loops/schedules) |
| `/finsocnet:mine <content_id>` | market-idea-miner |
| `/finsocnet:gaps` | open knowledge gaps |
| `/finsocnet:improve` | one self-improver run |
| `/finsocnet:feedback <type> <id> <+1\|-1> [comment]` | record feedback |
| `/finsocnet:skills` | core vs installed skills, versions, outdated |
| `/finsocnet:install-skill <link>` | skill-installer: check, review, confirm, install |

## CLI

| Command | Where |
|---|---|
| `fsh kb …`, `fsh eval …` | remote host |
| `fsh review list\|decide --type person`, `fsh explore add`, `fsh feedback` | remote host; an agent's answer about a person is a proposal, only `new` settles (`person-matcher`) |
| `fsh persons review` | remote host, only by the user, in a terminal |
| `fsh browser install`, `fsh browser doctor` | remote host; the Firefox of fsh: load it when the user has said yes, and what is missing |
| `fsh install <claude\|omp\|pi\|hermes\|codex\|openclaw\|all>` | where the harness runs |
| `fsh tui` | remote host |

## Principles to respect in every answer

- Every claim comes from a card with a citation; say when you add general knowledge.
- Show consensus (how many people) and contradictions, not only one view.
- Persons marked `private_source` (closed groups) are not exported to other harnesses.
