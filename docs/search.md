# Search

Three ways to look things up, from precise to broad.

| Want | Use |
|---|---|
| a cited answer to a question | skill [`fsh`](../skills/fsh/SKILL.md) (the agent) → `kb card search` |
| the best matches across everything stored, ranked, with filters | `fsh search` / `kb search` / the [dashboard](dashboard.md) |
| one exact thing by id | `kb card get`, `kb person get`, and for you `kb content view` |

**Who finds what.** The words of stored texts are for you (in a terminal, in the dashboard) and for a [locked session](sessions.md#an-agent-reads-for-you). An agent finds cards, people and rulebooks: its search looks into no text and no quote, by word or by meaning, and with `--types contents` it finds nothing and says why

## How matching works

Two indexes in the same database:

- **Keywords:** SQLite FTS5 (BM25; the same words and formula on a [server](configuration.md#postgresql)) over the canonical text of cards (subject, claim, conditions, terms, aliases, entities, quotes), segments, persons and rulebooks. Cards are written in a controlled vocabulary, so `10 EMA`, `ema_10` and `ten-day average` land on the same term.
- **Meaning:** every card, person, rulebook section and English segment has an embedding (float32 BLOB in `embeddings`). A query is embedded the same way and compared by cosine similarity. This finds paraphrases that share no words ("how many shares so one bad trade cannot hurt" → *risk at most 1.25% of equity*).

Results of both are fused with Reciprocal Rank Fusion (the vector ranking counts double). With no embeddings, search is exactly the keyword search; it never fails for lack of them.

**Model:** `BAAI/bge-small-en-v1.5` through fastembed (ONNX, CPU, 0.07 GB, 384 numbers per text, MIT licence). Change it in `config/embedding.yaml`, then run `fsh kb embed sync`. Vectors are kept per model; until the new ones are there, search uses words only and says so in `warnings`.

On the 30-case evaluation set, recall@10: keyword 0.956, semantic 0.879, **hybrid 0.978**. The model before (`snowflake/snowflake-arctic-embed-m`) had the same 0.978 in hybrid mode and 0.967 alone, with twice the memory for each vector.

**The model file** is fetched once, by the first command that needs it, from huggingface.co and the hosts of Hugging Face it redirects to (`*.huggingface.co`, `*.hf.co`); any other host is refused. The requests name the model and nothing else: no stored login, no cookie, no usage data. The usage reports of the ONNX runtime are switched off. A stored model needs no connection.

### Filters

A filter applies before the ranking, for every type and mode: no hit is lost because better ones of other people stood before it.

### Very common words

A word that is in nearly every text costs the most time and says the least. For the text of contents:

- When a filter leaves at most 200 contents, every word is looked up in the texts of these.
- Else a word that is in more than 5 % of all text segments is left out while three rarer words of the query remain.

`fsh kb embed sync` counts the common words (table `common_words`). Search uses that list for at most a week, and while at most one segment in twenty is newer; without a usable list it counts for itself, which takes a little longer.

### Changes

Each write of a vector gets the next number (`embeddings.seq`). A process that keeps the vectors in memory (`embed.Vectors`) loads only the rows with a higher number before it answers, so a card that another process wrote is in the next answer. A card that is retired or merged keeps its row with an empty vector and is found no more. After `kb card undo` it gets a new vector with the next `embed sync`.

## Make things searchable

```bash
fsh kb embed status            # what is embedded, what is pending, other models present
fsh kb embed sync              # incremental: only new or edited rows (cards, persons, rulebooks)
fsh kb embed sync --kinds segment    # content text (English only, see Languages)
```

The skill `fsh-cards` runs `embed sync` after new cards came. The first sync downloads the model (once, into `data/models/`). A sync that was stopped goes on where it was.

**After an update of fsh** that brings migration 008 and the smaller model: `fsh kb migrate` (a backup is taken first), then `fsh kb embed sync`, with `--kinds segment` as well when you embed content text. Until the first, a search by meaning works as before and loads all vectors each time; until the second, search uses words only and says so in `warnings`.

## Unified search

```bash
fsh search "how to size a position after a losing streak" --ui
fsh search "options theta" --types cards,skills --kind rule --evidence-min claimed
fsh search "breakout failure" --types contents --platform youtube --platform reddit --since 2026-01-01
fsh search "defense first" --types persons
fsh search "stop placement" --person tom-dante --mode semantic --limit 20
```

| Flag | Meaning |
|---|---|
| `--types cards,contents,persons,skills` | which kinds of data to search (default: all four); content hits are text passages grouped by content |
| `--mode auto\|hybrid\|semantic\|lexical` | `auto` = hybrid when vectors exist; `lexical` = words only: loads no vector and no model |
| `--kind --category --domain --horizon --evidence-min --instrument --min-persons` | card filters |
| `--platform --content-type --since --language --status` | content filters |
| `--person` (repeatable) | cards, content and rulebooks by trader |
| `--category` | for rulebooks: section (setup, entry, risk…) |
| `--limit N` | merged result size (default 30) |

The result has `results[]` (`type`, `id`, `title`, `snippet`, `relevance`, `ranks{lex,vec}`, `meta`), `facets` (hits per type) and `warnings` (a filter that does not apply to the chosen types is reported and ignored). Types are merged by *relevance*: each hit's score relative to the best hit of its type, times a small prior (cards 1.0, rulebooks 0.92, traders 0.88, content 0.8), so the best of every type interleave.

## Answering a question (agent flow)

`question → translate to English → Query Card → embed → search → read the cards → cited answer`

1. If the question is not English the agent restates it in English ([terms in other languages](../skills/fsh/references/glossary_vi_es_zh.md)).
2. It writes a **Query Card** (subject, vocabulary terms, aliases).
3. `kb card search --query-card q.json` runs BM25 and the embedded Query Card together.
4. The agent reads each hit, drops irrelevant ones, follows contradictions, and answers with the people, the source, its address and the card numbers; the quote it does not see, you do (`fsh card get <id> --citations`); a weak answer becomes a **gap** (`kb gap add`) that drives exploration.

## Languages

All embedded text is English. Cards already are. For other content:

1. The session that makes the cards of a text says in which language it is. No detector is built in. Until a content has a language it is not embedded.
2. When it is not English, the session also gives the English of the important segments. You can do both by hand, in a terminal: `kb translate detect-pending --by-source`, `set-language`, `pending` and `put`.
3. `kb embed sync --kinds segment` embeds the English text. Original text and quotes are never replaced.

Queries typed into the dashboard or `fsh search` are matched as typed: write them in English (or let the agent translate).

## Speed

`bench/scale.py` invents a database of 200,000 cards, 1,000,000 text segments, 20,000 contents and 5,000 people, and measures the whole search, with the embedding of the query:

```bash
uv run python bench/scale.py --size L --check     # exit 1 when a target is missed; about 1.5 GB of disk, removed at the end
uv run python bench/scale.py --size S --check     # a few seconds; part of the test suite
uv run python bench/scale.py --size L --check graph   # only the rows whose name starts so
```

| What | Target (median) |
|---|---|
| ordinary words | 250 ms |
| very common words | 700 ms |
| 100 people with their counts | 60 ms |
| the [graph](graph.md#speed) around a card, a person or a term, two steps | 100 ms, the busiest ones too |

These targets are for full size (`--size L`). A word search as a whole command (`fsh search … --mode lexical`), started new each time, on a database with vectors:

| Words | `--size S` | `--size L` |
|---|---|---|
| one or six ordinary words | 120 ms | 250 ms |
| very common words | 120 ms | 700 ms |

At `--size M` these commands are measured without a target. Under each of them stands the time of Python alone in the same rounds: it shows how busy the computer is.

Details: [`specs/10-semantic-search.md`](../specs/10-semantic-search.md).
