---
name: market-idea-miner
description: Mine one stored content item (video, podcast episode, thread, chat window, article, book, paper, filing, code) end to end — identify the people, transform each chunk into Knowledge Cards, attribute speakers, deduplicate against the knowledge base, commit, and enqueue mentioned people, books and links for exploration. Use after a platform skill fetched content, when the user says "mine this video/thread/book", "extract the rules from …", or /finsocnet:mine <content_id>.
license: MIT
compatibility: Requires the fsh repository (fsh kb CLI) and the knowledge-transformer, knowledge-dedup and person-matcher skills.
metadata:
  author: finsocnet
  version: "2.1.0"
  priority: "P0"
  status: ready
  phase: "1"
  spec: specs/03-pipelines.md
---

# Market Idea Miner

Orchestrates other skills for one content item. It has no script of its own; every step is a `kb` command or another skill's procedure.

## Procedure

1. `kb run start --skill market-idea-miner --goal "mine <content_id>" --harness <h> --model <m>` → `R`.
2. `kb content claim <content_id> --run R` → `lease`, `lease_until`: the content is yours for 30 minutes, and every write with `--run R` begins them anew. On `CONFLICT` another run is mining it (the message says until when), or it is done or failed: stop. Work left behind is found with `kb content list --status processing`: what has no `lease_until`, or one in the past, can be claimed.
   **`TEXT_LOCKED`**: the browser has read this text, and its words are not for an agent with a shell. Do not claim it, and look for no other way to the words: `fsh agent cards <content_id> --run R` starts a locked session that makes the cards. Its answer has `items` (cards stored) and `stopped` (null, or the code of what ended it early; the same command goes on where it stopped). Go on with step 7b. Exit 2 `AGENT_REFUSED` or 7 `AGENT_MISSING`: tell the user, who chooses a program with `fsh agent use`.
3. `kb content get <content_id> --meta-only` — title, platform, source, author, duration, status. Status `metadata_only` → the text is not fetched yet: fetch it with the platform skill first, or stop. A content with no `fetch_method` is refused by `card validate` (its text was not fetched by a skill): never create or edit content text yourself; abstract-only or metadata-only text yields no card (`docs/agent-guide.md`).
3b. **Language** (`translator` §1): if `contents.language` is empty, read the sample and `kb translate set-language`. A non-English content still yields English cards with source-language quotes; translate its segments afterwards (`translator` §2) so they become searchable.
4. **People first** (`person-matcher`): find owner/host/guests/author from title, description, source owner and the first segments. `kb person match` links with proof; the rest waits in `fsh review list`: answer it in batches as `person-matcher` says; the user decides. You need the cast before attributing quotes; a card is stored with its speaker also while the question waits.
5. `kb content chunks <content_id>` (default 12000 chars; books 8000; code 6000 via `--max-chars`). Chunks start after `processed_upto_seq`, so a resumed or extended content continues where it stopped.
6. For each chunk `NNN`:
   a. `kb content view <content_id> --from-seq A --to-seq B`
   b. `knowledge-transformer` → `data/work/R/<content-safe>/chunk_NNN.cards.json` → `kb card validate` until valid (or `[]` + skip file).
   c. `knowledge-dedup` → `chunk_NNN.decisions.json` → `kb card commit --run R`.
   d. `kb content done <content_id> --upto-seq B --cards <running total> --transformer kt-1.0 --run R` (checkpoint; on `CONFLICT` another run has the content by now: stop).
7. **Mentions**: collect people, books, papers, tools, channels and URLs worth exploring. For each: `kb queue add --target … --target-kind url|handle|person|book|paper|query --origin mention --origin-ref <content_id> --reason "<one line>" --priority <0..1> --run R`.
7b. `kb embed sync` (cards written in this run become semantically searchable; cheap and incremental).
8. If any person gained ≥ 5 citations in this run, list them for `person-skill-synthesizer` (run it now if the user asked for rulebooks).
9. `kb run end --run R --outcome success --stats '{"chunks": N, "cards_new": N, "cards_merged": N, "skipped_chunks": N}'`.

## Errors

| Situation | Action |
|---|---|
| validator keeps rejecting a correct-looking card | commit the rest, `kb lesson add --skill knowledge-transformer --kind instruction --observation …` |
| content unreadable / wrong language / empty transcript | `kb content fail <id> --error "<reason>" --run R` (claim it first) |
| `quote` is empty, `TEXT_LOCKED` | a text of the browser: the claim is yours to use, the quote is shown to the user only |
| interrupted | rerun the same procedure; `claim` + `processed_upto_seq` + idempotent commits make it safe |

## Chunk sizes

| Content | `--max-chars` |
|---|---|
| transcripts, threads, chats | 12000 |
| books, long PDFs | 8000 |
| code (Pine, Python) | 6000 |
