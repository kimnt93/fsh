<div align="center">

<img src="docs/assets/cover.svg" alt="fsh: AI agents read open sources such as podcasts, feeds, forums, GitHub and papers, keep what they learn in one SQLite file as cited Knowledge Cards, and answer by keyword and meaning" width="100%" />

# fsh

**An agent-operated knowledge network.** Your AI harness explores people, communities, channels and threads on any topic, in any language; turns what it reads into cited **Knowledge Cards**; keeps everything in **one SQLite file** (or on your own [PostgreSQL server](docs/configuration.md#postgresql)); and answers by keyword *and* meaning.

[Docs](docs/README.md) · [Getting started](docs/getting-started.md) · [CLI](docs/cli.md) · [Search](docs/search.md) · [Exploring](docs/exploring.md) · [Dashboard](docs/dashboard.md) · [Specs](specs/README.md)

<img src="docs/assets/demo.gif" alt="Terminal demo: explore a topic, skip what was already seen, search by meaning" width="92%" />

</div>

## Why it exists

Knowledge about markets (and anything else) is scattered across videos, podcasts, threads, chats, newsletters, forums, papers and code, in many languages, written by people who repeat, refine and contradict each other. fsh gives an AI harness (Claude Code, Codex, Hermes, Pi, OMP, OpenClaw) the tools to **find** those sources, **capture** them, **distil** them into atomic claims with exact quotes, **merge** duplicates with judgment, and **serve** cited answers, per-person rulebooks, consensus and contradictions.

**You are the only model in it.** Scripts fetch, store, validate, search and score; the agent reads, judges, translates and writes. No LLM API is called from a script. Skills follow the open [Agent Skills](https://agentskills.io) format.

## What you get

| | |
|---|---|
| **Knowledge Cards** | one atomic statement (`rule`, `setup`, `observation`, `mechanism`, `definition`, `metric`, `practice`) in a fixed grammar such as `IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position`, controlled vocabulary, citations with exact quote, segment and speaker |
| **Agent-judged deduplication** | `same / refines / related / contradicts / new`, logged with a rationale, atomic, undoable |
| **Search by keyword and meaning** | BM25 plus local embeddings (default model chosen from the [MTEB leaderboard](https://huggingface.co/spaces/mteb/leaderboard)) fused in the same database; one query across cards, content text, people and rulebooks with filters and ranking → [Search](docs/search.md) |
| **Everything in English for search** | a session finds the language of a text and gives its English; questions are translated into a Query Card before embedding → [Search → Languages](docs/search.md#languages) |
| **Explore any topic** | no topic limit in any explorer; knowledge gaps drive exploration; a discovery recipe per platform; **visited-item tracking** so nothing is looked at twice → [Exploring](docs/exploring.md) |
| **Open sources first** | podcasts, RSS and newsletters with a feed, forums, Stack Exchange, Hacker News, Bluesky, GitHub, papers, web pages and documents. Sites that warn against automated reading are off until you turn one on → [Sessions](docs/sessions.md) |
| **Honest data** | every card cites text a skill fetched (`fetch_method`), quotes are verified verbatim, and `fsh kb audit` measures completeness and provenance instead of trusting an agent's summary → [Agent guide](docs/agent-guide.md) |
| **People first, not channels** | discover the people who publish market and economics knowledge (traders, portfolio managers, executives, economists, professors, authors), then their channels and papers; canonical persons across platforms, roles per citation, rulebooks per person, **avatars stored as files** → [People](docs/persons.md) |
| **CLI first** | one JSON envelope per command; add `--ui` for a terminal view; the only server is the local page of its owner, and no API for others → [CLI](docs/cli.md) |
| **Dashboard** | `fsh dashboard`: overview, search while you type, cards with every quote, people, the graph, your sites, and the questions that wait for you, in your browser; it runs on your computer alone, opens with a link that works once, and saves nothing: you confirm your answers in a terminal → [Dashboard](docs/dashboard.md) |
| **Your logins stay yours** | you log in in your own browser and bring the cookies of one site at a time; they stay in one protected folder of this computer. fsh reads there and changes nothing, with a Firefox of its own that has its sandbox and no open port, and it asks for no password → [Sessions](docs/sessions.md) |
| **Self-improving** | failed searches become gaps, and gaps say what is read next; past decisions are judged again; what an agent finds wrong in its instructions it writes down as a lesson, and changes nothing itself → [Operations](docs/operations.md) |
| **Six skills** | an agent learns fsh from six short pages; the instructions of a session have a version, every new card names it, and another one counts only when you activate it or a gate has passed → [Skills](docs/skills.md) |
| **Words of strangers stay away from your shell** | the agent that you chat with gets claims, names, titles and numbers, no word of a stored text; an agent program without a shell reads for it → [Sessions](docs/sessions.md#an-agent-reads-for-you) |

<div align="center">
<img src="docs/assets/dashboard-search.png" alt="The dashboard on an invented store: hits for the word breakout, each with its support" width="80%" />
</div>

## How it works

```
fsh read  ────────fetch──► contents + segments ──► a session writes Knowledge Cards ─► validate ──► dedup (agent decides) ──► commit
 (podcasts, feeds,         (knowledge.db:           (claim grammar, controlled       kb card      same / refines / related       atomic,
  forums, papers, code,      SQLite + FTS5 +          vocabulary, exact quotes,        validate     / contradicts / new            logged
  web pages, files)          embeddings)              English)                                                                      │
                                                                                                                                   ▼
 question (any language) ─► translate ─► Query Card ─► embed ─► kb search (BM25 + vectors) ─► cited answer ─► weak? ─► gap ─► explore
```

Read [Concepts](docs/concepts.md) for the model, [`specs/`](specs/README.md) for the design and decisions (ADRs).

## Quick start

```bash
git clone https://github.com/lazyquant-org/fsh && cd fsh && ./install.sh          # or: uv sync
uv run fsh kb init                                                       # creates the database (fsh home shows where)
uv run fsh kb doctor                                                     # "ok": true
uv run fsh install all                                                   # slash commands and the six skills for your harnesses

uv run fsh explore add "pairs trading"                                   # any topic, URL, @handle or query
# in your harness:  /finsocnet:explore-step     /finsocnet:search should I hold overnight?     /finsocnet:strategy <person>

uv run fsh kb embed sync                                                 # make cards searchable by meaning
uv run fsh search "how to size a position after a losing streak" --ui    # terminal view; without --ui: JSON
uv run fsh dashboard                                                     # the same in your browser, on this computer alone
```

Without a checkout: `uv tool install "fsh @ git+https://github.com/lazyquant-org/fsh"`, then `fsh kb init`. Install, upgrade and remove step by step, with a text to give to your agent: [INSTALL.md](INSTALL.md). The old command `finsocnet` starts the same program until 2027-06-30.

Needs `uv`, Python ≥ 3.12, SQLite ≥ 3.38 (about 0.1 GB for the embedding model). Speech to text and scanned pages are extras (`uv sync --extra audio`, `--extra ocr`). Logging in to a site, and the agent that reads it for you: [Sessions](docs/sessions.md). Everything else: [Getting started](docs/getting-started.md).

## Documentation

| | |
|---|---|
| [docs/](docs/README.md) | the platform documentation: getting started, concepts, CLI, search, exploring, people, skills, sessions, dashboard, configuration, operations, troubleshooting |
| [specs/](specs/README.md) | design and decisions: database, Knowledge Cards, pipelines, sessions, platform skills, evaluation, harness integration, semantic search, visited items, images, UI; the implementation checklist and what still waits for you |
| [INSTALL.md](INSTALL.md) | install, check, upgrade and remove fsh and its skills, by you or by your agent |
| [`skills/`](docs/skills.md) | the skills with which an agent uses fsh |
| [AGENTS.md](AGENTS.md) | the operating guide and hard rules for agents working in this repository, and which skill to open before you change fsh |

## Status

Implemented and tested offline (`make verify`, also run by GitHub on every pull request; the tests of the browser use the Firefox of fsh on pages of this computer and are skipped where it is not loaded). What was checked against real sites, and what still needs your machine (real harness installs, independent review of the evaluation sets), is listed in [`specs/09-checklist.md`](specs/09-checklist.md) and in each skill's `references/platform_notes.md`.

## Responsible use

fsh reads only what [`config/sources.yaml`](config/sources.yaml) lists as open, asks the robots.txt of a site first, and keeps to the pace in that list. Sites that warn against automated reading are off until you turn them on yourself, under their warning ([Sessions](docs/sessions.md#sites-with-a-warning)). fsh works around no check and no block. What the browser has read is shown to you and to an agent program without a shell, never to the agent that you chat with ([why](docs/sessions.md#an-agent-reads-for-you)). A page that a site does not show to fsh is left alone. Platform logos in the cover image belong to their owners and are shown only to name the platforms the skills read. Nothing here is investment advice.

## Licence

The code of fsh is under the [MIT licence](LICENSE). The libraries that it installs keep their own licences. The extra `audio` installs `av`, whose ready-made package holds `libx264` and `libx265` under the GPL, version 2 or later: this matters if you pass on an environment or an image with it. [What the extras bring](docs/getting-started.md#two-extras).
