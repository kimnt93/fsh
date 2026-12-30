# Exploring: discovery, visited items, new sites

fsh finds people, communities, channels and threads on **any topic**. Finance is the miner's interest (it writes cards where there is finance knowledge), not a filter on what explorers may find, store or follow. Everything fetched is stored. You search its words in your terminal and in the dashboard; an agent searches the cards made of it ([Search](search.md)).

## People first

Exploration starts from **who** publishes, not from what an algorithm shows. A seed that is a name, a field or a profession ("famous portfolio managers", "professors of asset pricing", "Jane Professor") goes through the skill [`fsh-people`](../skills/fsh-people/SKILL.md): it finds the people in scope (traders, PMs, executives, economists, professors, authors, regulators), creates them with profession, affiliation and relevance, links their sources everywhere and queues them. A source found by search is attached to its owner in the same way. See [People](persons.md).

## The explore queue

```bash
fsh explore add "pairs trading"                         # a query (any topic, any language)
fsh explore add https://quant.stackexchange.com/questions/tagged/risk-management
fsh explore add https://github.com/<name> --person    # a person's profile: the agent explores the whole person
fsh explore add https://news.ycombinator.com/item?id=44180862 --priority 0.8 --reason "quant discussion"
fsh kb queue list
```

`explore add` classifies the target with `core/dispatch.py` (address → source and action). One **explore step** (skill [`fsh-read`](../skills/fsh-read/SKILL.md); `/finsocnet:explore-step`): take the next queue items, read each (`fsh read --item <id> --ingest`, for a site with a warning `fsh agent read --item <id>`), let a session make cards of what came (`fsh agent cards`), enqueue what it discovered, update the item (`done` / `failed` / `deferred`), end the run. Safe to repeat and to run in parallel; schedule with `/loop 30m /finsocnet:explore-step`, or let `fsh agent run --for 30m` do it without anybody: it takes a text without cards, an item of the queue and open questions about people in turn.

### Who works on what

Several agents can explore and mine at the same time. `kb queue next --run R` and `kb content claim ID --run R` give an item to one run for 30 minutes, and answer with a number (`lease`) and the end (`lease_until`). Every write of that run (a content, cards, a checkpoint) begins the 30 minutes anew. When a run crashes, nothing has to be cleaned up: 30 minutes after its last write the next one who asks gets the item. If the first run comes back after that, its `queue update` or `content done` gets `CONFLICT` and changes nothing.

An item that was handed out five times and never finished is `failed`, with the reason in `fsh kb queue list --status failed` or `fsh kb content get <id> --meta-only`. To try it again: `kb queue update <id> --status pending`, or `kb content claim <id> --reprocess`. Items that nobody holds can also be set to `skipped` by hand. The rules are in [`specs/01-database.md`](../specs/01-database.md) §3.4.

A source of which 20 texts in a row brought no new card is [paused](improving.md#a-source-that-brings-nothing): `kb queue next` and `fsh agent run` pass its items over until `fsh improve resume <source>`.

An item that a locked session has found on a page shows no address to an agent (`origin_ref` begins with `session:`), and `kb queue next` leaves it out. `fsh agent read --item <id>` reads it, and `fsh agent run --for 30m` takes such items by itself ([Sessions](sessions.md#an-agent-reads-for-you)).

Where items come from: your seeds, **knowledge gaps** (a question the base could not answer becomes search queries), people and books mentioned in mined content, cross-platform links, search results, source refreshes. Priorities and the loop are in [`specs/06-explore-improve-eval.md`](../specs/06-explore-improve-eval.md).

A gap closes like this (a real run on this database: pairs trading → 9 cards from 3 Stack Exchange threads):

```
kb card search → weak → kb gap add → queue item (origin gap) → search + fetch + mine → kb card search again → kb gap update --status filled --filled-by <card ids>
```

## Discovering communities on any topic

The skill `fsh-read` has a page for each source; for a topic `T`:

| Where | Command |
|---|---|
| Podcasts | your own web search for the show, then `fsh read podcast list "<feed or Apple page>"` |
| Stack Exchange (any of ~180 sites) | `fsh read stackexchange search "T" --site <slug>` |
| Forums (any engine) | `fsh read forum detect "<address>"` → `fsh read forum list "<board>"` |
| Newsletters, blogs | `fsh read feed discover "<site>"` |
| Code, papers | `fsh read github search "T"` (no topic filter unless `--topic`), `fsh read openalex search`, `fsh read arxiv search` |
| Books (the record, not the text) | `fsh read crossref search "T"`, `fsh read openlibrary fetch <ISBN>` |
| anything else | an address that you, a feed or a stored text names → `fsh read page fetch` |

Pick communities by activity and distinct authors, enqueue them (`kb queue add … --origin search_result --action crawl_source`), and mark dead ends so they are not offered again.

## Visited items

Every reader records the items it shows you (when the call has a run) in `seen_items`, keyed by the canonical item id. So a search or a list can tell you what you already looked at, even if you never stored it.

```bash
fsh read hackernews search "pairs trading" --limit 25 --new-only --run $R
```

Each item has `visited` (`null`, `seen`, `queued`, `fetched`, `skipped`, `failed`), `seen_count` and `known` (true for stored, fetched or skipped items). `--new-only` hides known items (`hidden_known` tells how many). `list --enqueue` queues only unseen items. `list --catalog` stores every unseen listed item as a metadata-only content (title, url, kind, duration, views), which discovers a whole channel or archive in one call. Decisions you make stick:

```bash
fsh kb seen mark --key hackernews:44180862 --status skipped --note "off topic" --run $R
fsh kb seen check hackernews:44180862
fsh kb seen list --status skipped --platform hackernews
fsh kb seen stats
```

A later sighting never undoes a decision. `--no-track` disables recording for one call. Details: [`specs/11-explore-visited-open-topics.md`](../specs/11-explore-visited-open-topics.md).

## Only what is new

`list <source> --enqueue --save-cursor --run R` takes a feed, a podcast, a user on Hacker News, Bluesky or GitHub, or a tag or user on Stack Exchange from where the last such call ended:

- The first call takes the newest entries, up to `--limit`. The next one brings what came since then, and after that the older ones that the limit had cut off. With 80 entries and `--limit 50` that is 50, 30, none.
- fsh notes the place only when the entries were queued (`--enqueue`) or stored (`--catalog`). A call that only shows them, breaks off or could not store one leaves it where it was, and the warning `position_kept` says so. So nothing is lost.
- `--cursor` turns pages by hand and does not move the place.
- A feed that did not change is not loaded again: fsh sends back the `ETag` or the `Last-Modified` that this address gave it, to this address alone, for 7 days. The request counts like every other.

Two things it cannot see: a post on Bluesky that carries an older date than the posts already taken, and an entry that appears on a site more than an hour after the time it carries (feeds have neither limit).

## Respectful by default

`config/sources.yaml` is the one list of what fsh may read. Every request for a page, a picture, an audio file or a document goes through one client (`fsh/core/http.py`), and it asks four questions first:

1. **Whose address is it?** The entry that names the host, else `page`, which counts each host by itself. A site with a warning gets no plain request, also not through a redirect; every step of a redirect is asked again.
2. **Is it a public address?** `http` and `https` on their usual ports, and only addresses of the internet: `127.0.0.1`, `10.0.0.5` and names that lead there are refused. fsh connects to the address it has checked. It never goes from `https` back to `http`.
3. **Does its robots.txt allow it?** It is asked before the first page and kept for 24 hours. What it closes for `fsh`, for everybody, for `Claude-User` or for `ChatGPT-User` is not read. No robots.txt (400 to 499) means open; an error of the server or no answer means closed, for an hour.
4. **Is it this source's turn?** The gap from start to start, and the requests of an hour and a UTC day. All processes and home folders of one user share these counts, a repeated request counts too, and each is counted before it is sent. fsh waits out the gap; a full day ends with exit 4 and `retry_after_sec`.

| Source | Gap | At most |
|---|---|---|
| arXiv | 15 s | 1,000 a day |
| Semantic Scholar | 3 s | 500 a day |
| podcasts (Apple) | 3 s | 1,000 a day |
| Hugging Face, OpenAlex, Hacker News, Bluesky | 1 s | 1,000 a day each |
| Crossref | 2 s | 1,000 a day |
| Open Library | 2 s | 200 a day |
| Wikidata | 6 s | 200 a day |
| Stack Exchange | 1 s | 300 a day |
| GitHub | 1 s | 60 an hour |
| every other host: pages, feeds, forums, documents, audio | 5 s | 200 a day for each host |

After an answer 401, 403 or 451 the source is closed for 24 hours. An answer 429 ends the command with the time to wait; an error of the server or of the connection is tried again at most twice, and each try waits for its turn. fsh sends no key, no mail address and no cookie, and its user agent says that it is fsh. When a site does not show a page to fsh, or wants a check, fsh leaves it: it works around nothing.

**What this closes today** (robots.txt files as read by hand on 2026-12-26 and 2026-12-27): the interface of arXiv (a paper is read from its page and its PDF on `arxiv.org`, which are open, and the search asks Hugging Face), the search of Open Library (`Disallow: /search`; a title is searched at Crossref, an ISBN is read at Open Library) and that of Wikidata (`Disallow: /w/`; a person's record is read by its number, `fsh read wikidata fetch Q80`), and the search for podcasts (`itunes.apple.com`: `Disallow: /search*`; a show is read by its feed or its number at Apple). The search of Bluesky wants a login, so there is none here. When a site changes its robots.txt, fsh follows within a day.

**What the limits do not cover:** the embedding and speech models come from huggingface.co through the libraries that load them. A clock that is set back frees nothing; one that is set ahead counts as time that has passed.

Sites with a warning are off until you turn them on ([Sessions](sessions.md#sites-with-a-warning)).
