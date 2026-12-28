# Web UI

A Next.js app in [`web/`](../web/) for people who prefer a browser. It contains **no Python API**: every page calls `fsh` through Next route handlers (`execFile`, argument vectors, never a shell string), so it shows exactly what the CLI returns.

## Run

```bash
make web-install && make web-build && make web-start      # http://localhost:3000
# development: make web-dev
# Docker: make docker-build && make docker-up              # web on http://localhost:3001; CLI: docker compose exec worker uv run fsh ...
```

It runs from the repository root (it finds `pyproject.toml`) and uses the database that `fsh home` names; restart it after a change of the home folder. `uv sync` puts the `fsh` command it starts into `.venv`; without a checkout `fsh` must be on `PATH`.

It is made for you, so it shows the words that the browser has read, which `fsh` keeps from agents ([Sessions](sessions.md#an-agent-reads-for-you)). Started by an agent program, it does not. It has no password: whoever can open its address reads what it shows, a program on this computer too.

## Pages

| Page | What |
|---|---|
| **Search** (`/search`) | everything in one box, see below |
| Dashboard | counts, health (`kb doctor`), contents by status, recent runs |
| Cards | filter and read Knowledge Cards, citations, links, history |
| Traders | persons with avatars; rulebooks, cards, profile and appearances in a modal |
| Content, Sources | stored items with a viewer for segments; sources and their crawl state |
| Skills | the catalogue and each SKILL.md |
| Vocabulary | the controlled terms |
| Operations | runs, dedup decisions, gaps, the explore queue |

## Search

One query over **cards, content text, traders and rulebooks**, ranked in one list.

- **Mode:** Auto (hybrid when vectors exist), Hybrid, Semantic (meaning only: finds paraphrases that share no words), Keyword (FTS5 only). A status line shows whether the semantic index is ready, the model and the number of vectors.
- **Data types:** toggle cards / content / traders / rulebooks; each chip shows how many hits that type produced. Search all, then read the merged ranking.
- **Filters** (by the types selected): cards — kind, category, evidence at least, horizon, minimum persons; content — platform, published since, language; rulebooks — section; any — trader ids.
- Each hit shows a relevance bar, `meaning #n` / `keyword #n` badges (where it ranked in each index), a highlighted snippet and metadata; click to open the card, the content viewer or the trader.
- The URL holds the query, mode and types, so searches can be shared.

The first semantic query after a pause loads the model (about a second); later ones are answered from memory. Queries are matched as typed: use English ([Search → Languages](search.md#languages)). Run `fsh kb embed sync` after new content so it shows up by meaning.

## API routes (all call the CLI)

`GET /api/search?q=…&mode=…&types=…&kind=…&category=…&evidence_min=…&horizon=…&min_persons=…&person=…&platform=…&content_type=…&since=…&language=…&limit=…` · `GET /api/embed` · `GET /api/media/<path>` (only images under `media/` in the home folder) · plus the page data routes (`/api/cards`, `/api/persons`, `/api/content`, `/api/stats`, …). Bad `mode`, `types` or an empty `q` return 400.

Design and acceptance: [`specs/15-cli-ui-and-web.md`](../specs/15-cli-ui-and-web.md). The UI needs the Node version of your Next.js install; `web/AGENTS.md` notes that this Next.js differs from older versions, so read `web/node_modules/next/dist/docs/` before changing it.

## Speed

The web UI starts the `fsh` command for every request (`.venv/bin/fsh` of the checkout, else the one on `PATH`); the [helper process](cli.md#the-helper-process) of the CLI keeps the model and the vectors in memory and gives the answer. Read results are also cached while the database and its WAL are unchanged (an agent's write shows on the next request). No route takes a command: what comes from a request reaches `fsh` only as the value of a fixed option or as a word behind `--`.

The page loads nothing from other hosts: fonts are those of the system, and the telemetry of Next.js is off. `npm install` and `npm run build` ask registry.npmjs.org only.

## What the pages show

- **Cards** show who said it (pictures and names) and a link to the source; the card detail lists every citation with the person, the verified quote and a link that opens the place (YouTube at the second, PDF at the page).
- **People** (formerly "Traders") lists everyone in scope with profession, affiliation, card and source counts; the profile has Overview (bio, facts, links grouped by kind with evidence on hover, identifiers), Cards, Sources (listed / fetched / mined per source) and Rulebook. Markdown renders like GitHub (tables, task lists, code).
- Every request shows a progress bar under the header; lists show skeletons while they load.
