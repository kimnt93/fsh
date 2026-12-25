# Exploring: discovery, visited items, new sites

fsh finds people, communities, channels and threads on **any topic**. Finance is the miner's interest (it writes cards where there is finance knowledge), not a filter on what explorers may find, store or follow. Everything fetched is stored, searchable by text and, once translated and embedded, by meaning ([Search](search.md)).

## People first

Exploration starts from **who** publishes, not from what an algorithm shows. A seed that is a name, a field or a profession ("famous portfolio managers", "professors of asset pricing", "Jane Professor") goes through [`people-discoverer`](../.agents/skills/people-discoverer/SKILL.md): it finds the people in scope (traders, PMs, executives, economists, professors, authors, regulators), creates them with profession, affiliation and relevance, links their sources everywhere and queues them. A source found by search is attached to its owner with `person-matcher`. See [People](persons.md).

## The explore queue

```bash
fsh explore add "pairs trading"                         # a query (any topic, any language)
fsh explore add https://quant.stackexchange.com/questions/tagged/risk-management
fsh explore add https://github.com/<name> --person    # a person's profile: the agent explores the whole person
fsh explore add https://news.ycombinator.com/item?id=44180862 --priority 0.8 --reason "quant discussion"
fsh kb queue list
```

`explore add` classifies the target with `core/dispatch.py` (URL pattern → platform skill and action). One **explore step** (skill `source-explorer`; `/finsocnet:explore-step`): take the next queue items, run the platform script (`search`, `list`, `profile`, `fetch --ingest`), mine what was fetched, enqueue what it discovered, update the item (`done` / `failed` / `deferred`), end the run. Safe to repeat and to run in parallel; schedule with `/loop 30m /finsocnet:explore-step`.

Where items come from: your seeds, **knowledge gaps** (a question the base could not answer becomes search queries), people and books mentioned in mined content, cross-platform links, search results, source refreshes. Priorities and the loop are in [`specs/06-explore-improve-eval.md`](../specs/06-explore-improve-eval.md).

A gap closes like this (a real run on this database: pairs trading → 9 cards from 3 Stack Exchange threads):

```
kb card search → weak → kb gap add → queue item (origin gap) → search + fetch + mine → kb card search again → kb gap update --status filled --filled-by <card ids>
```

## Discovering communities on any topic

The `source-explorer` skill carries a recipe per platform; for a topic `T`:

| Where | Command |
|---|---|
| Podcasts | `podcast.py search "T"` |
| Stack Exchange (any of ~180 sites) | `stackexchange.py search "T" --site <slug>` |
| Forums (any engine) | `forum.py detect <url>` → `forum.py list <board>` |
| Newsletters, blogs | `rss.py discover <site>` |
| Code, papers | `github.py search "T"` (no topic filter unless `--topic`), `research.py search`, `papers.py search` |
| anything else | an address that you, a feed or a stored text names → `web.py fetch` |

Pick communities by activity and distinct authors, enqueue them (`kb queue add … --origin search_result --action crawl_source`), and mark dead ends so they are not offered again.

## Visited items

Every platform script records the items it shows you (when the call has a run) in `seen_items`, keyed by the canonical item id. So a search or a list can tell you what you already looked at, even if you never stored it.

```bash
uv run .agents/skills/hackernews-explorer/scripts/hackernews.py search "pairs trading" --limit 25 --new-only --run $R
```

Each item has `visited` (`null`, `seen`, `queued`, `fetched`, `skipped`, `failed`), `seen_count` and `known` (true for stored, fetched or skipped items). `--new-only` hides known items (`hidden_known` tells how many). `list --enqueue` queues only unseen items. `list --catalog` stores every unseen listed item as a metadata-only content (title, url, kind, duration, views), which discovers a whole channel or archive in one call. Decisions you make stick:

```bash
fsh kb seen mark --key hackernews:44180862 --status skipped --note "off topic" --run $R
fsh kb seen check hackernews:44180862
fsh kb seen list --status skipped --platform hackernews
fsh kb seen stats
```

A later sighting never undoes a decision. `--no-track` disables recording for one call. Details: [`specs/11-explore-visited-open-topics.md`](../specs/11-explore-visited-open-topics.md).

## Respectful by default

Per-platform budgets (`config/budgets.yaml`: per minute / hour / day and human-like delays) are enforced inside the shared HTTP layer. When a site does not show a page to fsh, or wants a check, fsh leaves it: it works around nothing. Sites that warn against automated reading are closed ([Skills](skills.md#closed)).
