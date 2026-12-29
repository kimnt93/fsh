# 03 — Agent Pipelines: Mining, Dedup, Search, Persons

Each section is the normative procedure for one skill. SKILL.md files copy these procedures (shortened) and link here.

Common rules for every pipeline:
- Start: `kb run start --skill <skill> --goal "<goal>" --harness <h> --model <m>` → `run_id`. Pass `--run <run_id>` to every write.
- Work files go to `data/work/<run_id>/`.
- End: `kb run end --run <id> --outcome success|partial|failed --stats '{…}'`.
- Anything surprising (validator rejects something that looks right, a platform changed, a repeated mistake) → `kb lesson add`.

---

## 1. Mining One Content Item (`fsh-cards`)

> An agent does this in a locked session, with the tools of 04 §9 in the place of the commands below: `text` for `content view`, `hand_in` for `validate`, `candidates` and `commit`, `done` for `content done`. Outside a session these commands answer an agent `TEXT_LOCKED`; a person in a terminal uses them as they stand here. The order and the rules are the same.

### 1.1 Procedure

```
1. kb content claim <id>                        → a lease of 30 minutes, renewed by every write of the run (01 §3.4); CONFLICT if another run holds it
2. kb content get <id> --meta-only              → title, platform, source, author, duration, process_status
3. Person context (§5): identify owner/host/guests BEFORE transforming
     kb person match --content <id> ; kb person match --file mentions.json  → linked | review (waits, §5.2) | new (kb person upsert)
4. kb content chunks <id> --max-chars 12000 --overlap 2
5. for each chunk:
     a. kb content view <id> --from-seq A --to-seq B
     b. transform (02 §5.2) → chunk_NNN.cards.json → kb card validate (fix until valid)
     c. dedup (§3) → chunk_NNN.decisions.json → kb card commit
     d. kb content done <id> --upto-seq B --cards <total so far>   (checkpoint; safe to resume)
6. Mentions: collect people, books, papers, tools, channels, URLs mentioned in the content that look useful
     → kb queue add --origin mention --origin-ref <id> --reason "<one line>" --priority <0..1>
7. If any person gained ≥ 5 new cards in this run → note it for a rulebook (§7)
```

On any script error, follow the exit-code table (00 §3.3). If the content cannot be processed (unreadable, wrong language detection, empty transcript): `kb content fail <id> --error "<reason>"`.

### 1.2 Chunk view format (`kb content view`)

```
CONTENT youtube:abc123def45 | video | "Selling into strength — my exact rules" | 2026-09-02
SOURCE  youtube:channel:UCxxxx (Example Swing Trader) | owner person: example-swing-trader
PEOPLE  example-swing-trader (owner)
SEGMENTS 40-61 of 0-212
[#40 | 12:15-12:40 | speaker ?] …
[#41 | 12:40-13:05 | speaker ?] so what I do is, once it's up like 3, 4 days after the breakout I sell a third …
[#42 | 13:05-13:31 | speaker ?] …
```
- Transcript locator shown as `mm:ss-mm:ss` (or `h:mm:ss`); comments as `comment <id> | <author> | score N`; pages as `page N`; code as `code <path>:<l1>-<l2>`.
- `speaker` shows `segment.person_id` if attributed, else `speaker_hint`, else `?`.
- Overlap segments from the previous chunk are prefixed with `(context)` and must not produce new cards.

### 1.3 Chunk sizing

| Content | `--max-chars` | Why |
|---|---|---|
| transcripts, threads, chats | 12000 | enough context for speaker attribution |
| books / long PDFs | 8000 | dense text, more cards per char |
| code (Pine, Python) | 6000 | read fully |

---

## 2. Candidate Retrieval Algorithm (`fsh.core.cards.candidates`, `fts.py`)

Deterministic for a given database and model: BM25 sub-queries plus, when card embeddings exist, the cosine ranking (ADR-009), fused with RRF. Used by both `kb card candidates` (dedup) and `kb card search` (search).

### 2.1 Input normalization

- `T` = card/query `terms` ∪ `broader` of each term (one level) ∪ `broader_terms` (query only).
- `A` = `aliases` (+ for queries: phrases in `question` matched to vocabulary aliases via `vocabulary_fts`, mapped back to term keys and added to `T`).
- `S` = significant words of `subject`: tokens after removing English stopwords and grammar keywords (`IF THEN AND OR WHEN TENDS TO CAUSES BECAUSE IS HAS IMPROVES HURTS WITHIN UNTIL`), length ≥ 3.
- `C` = significant words of `claim` (same filter), at most 15, keeping the order of first appearance.
- `E` = `entities`.

### 2.2 Sub-queries

Each token is quoted for FTS5 (`"token"`, with internal `"` doubled). Empty sub-queries are skipped.

| id | FTS5 MATCH expression | Purpose |
|---|---|---|
| q_terms | `terms : ("t1" OR "t2" …)` over `T` | vocabulary overlap |
| q_subject | `subject : ("s1" OR "s2" …)` | same topic wording |
| q_claim | `{claim conditions} : ("c1" OR "c2" …)` | statement wording |
| q_alias | `{aliases quotes} : ("a 1 phrase" OR …)` (phrases) | user/source wording |
| q_entities | `entities : ("e1" OR …)` | same ticker/event |
| q_agent_i | each `fts_queries[i]` from a Query Card, run as given; on FTS syntax error → skip, add warning | agent-crafted |

Each sub-query: `SELECT rowid, bm25(knowledge_cards_fts, 3.0, 2.0, 1.0, 4.0, 1.5, 1.0, 0.5) AS s FROM knowledge_cards_fts WHERE knowledge_cards_fts MATCH ? ORDER BY s LIMIT 50` (column weights in schema order: subject, claim, conditions, terms, aliases, entities, quotes).

### 2.3 Fusion and filtering

1. Reciprocal Rank Fusion: `score(card) = Σ_q 1 / (60 + rank_q(card))` over sub-queries where the card appears (rank starts at 1).
2. Join `knowledge_cards` and keep `status = 'active'`.
3. Apply filters (search only): `kind`, `domain`, `category`, `horizon`, `instruments` (any overlap), `person_id` (card has a citation by that person), `evidence_level_min` (ordered anecdotal < claimed < backtested < audited), `min_persons` (from `card_stats`).
4. Dedup only: exclude cards created in the same run from the same content and segment (they were split from the same quote on purpose) — they are still returned under `siblings` for reference.
5. Return the top `limit` with: full card, `support` (§3.6, of today), `card_stats`, up to 2 citations (highest attribution confidence), and `score_debug` (`{q_terms: rank, q_subject: rank, …}`).

The algorithm must be stable: same DB + same input → same output order (ties broken by card id ascending).

---

## 3. Deduplication (`fsh-cards`)

### 3.1 Procedure (agent, per chunk)

```
1. kb card candidates --file chunk_NNN.cards.json --limit 10
2. For each new card i, read it next to its candidates. For each candidate decide one of:
      same        same claim, same conditions, same action/direction  (wording may differ)
      refines     same claim; the new card adds conditions, numbers, variants or exceptions
      related     same subject or setup family, different claim
      contradicts same conditions, opposite or incompatible action/outcome
      disputes    the speaker says that this claim is wrong, and states no rule of their own
      unrelated   ignore
3. Final decision for card i:
      a card that only rejects a candidate's claim → decision disputes, target = that candidate
      any 'same'        → decision same,   target = the best 'same' candidate
      else any 'refines'→ decision refines, target = the best 'refines' candidate, with 'updates'
      else              → decision new | related | contradicts (insert), with links to every
                          related / contradicts candidate
4. Write chunk_NNN.decisions.json (array, schema §3.3) → kb card commit --file … --run R
5. On CONFLICT (target merged/retired meanwhile): re-run candidates for that card and decide again.
```

### 3.2 Decision rules

1. `same` requires: compatible `conditions`, same `action` (or both `NONE`), same `horizon` (or one is `n/a`), overlapping `instruments`. Same topic is never enough.
2. Opposite direction or incompatible outcome under the same conditions is `contradicts`, never `same`.
3. Different people stating the same claim → `same`. One card, many citations; `card_stats.persons` is the consensus.
4. When a candidate is broader and the new card is a special case with a different action → `related` with relation `example_of` or `refines` link, not a merge.
5. When unsure between `same` and `related` → choose `related`. A missed merge is cheap (the re-dedup sweep can merge later); a wrong merge loses information.
6. If there are no candidates: decision `new`, `candidate_ids: []`, rationale `"no candidates"`.
7. "X does not work" without a rule of one's own → `disputes`: the quote goes to the card as one against it, and no card is made. With a rule of one's own ("do Y instead") → `contradicts`: an own card, and an open contradiction between the two (§3.6). The evidence level of `new_card` is that of the quote.
8. A paraphrase with stronger evidence is `same`: the quote brings its own evidence, and fsh raises the card (`CNF-R7`, §3.6). It is `refines` only when the source also adds a condition, a number, a variant or an exception to the rule itself.

### 3.3 Decision JSON (`decision.schema.json`)

```json
{
  "new_card": { "...full card as in 02 §2.1, including citation..." },
  "candidate_ids": [41, 77],
  "decision": "refines",
  "target_card_id": 41,
  "updates": {
    "conditions_add": ["slower stocks use ma_20"],
    "numbers_set": {"trail_ma_slow": 20},
    "aliases_add": ["the 20"],
    "terms_add": ["ma_20"],
    "notes_append": "Variant: ma_20 for slower stocks (youtube:abc123def45).",
    "evidence_level_upgrade": null,
    "invalidation_set": null
  },
  "links": [
    {"to_card": 77, "relation": "related", "rationale": "Same setup family; 77 is the initial stop rule."}
  ],
  "rationale": "Same partial-then-trail rule as 41; new card adds the ma_20 variant for slower stocks."
}
```

### 3.4 Allowed `updates` (refines)

| Field | Effect | Constraint |
|---|---|---|
| `conditions_add` | append to `conditions_json` | ≤ 12 total |
| `numbers_set` | set keys in `numbers_json` | must not overwrite an existing key with a different value; conflicting numbers → put in `notes_append` instead |
| `aliases_add`, `terms_add`, `entities_add` | union | terms must exist in vocabulary |
| `notes_append` | append to `notes` with a newline | ≤ 500 chars total |
| `evidence_level_upgrade` | raise `evidence_level` | only upward; the level that the card has already is no error and changes nothing. The evidence of the new quote raises the card without it (`CNF-R7`) |
| `invalidation_set` | set when currently null | |

`claim`, `subject`, `kind`, `action` are never changed by `refines`. If they need to change, `kb card update` does it, with a reason.

### 3.5 Few-shot decisions (`skills/fsh-cards/references/decision_examples.md`, ≥ 10)

Required cases: same claim from two people (→ same); same rule with an added variant (→ refines); same setup, different exit (→ related); same conditions, opposite action (→ contradicts); general vs special case (→ related, `example_of`); same subject, different timeframe (→ related); paraphrase with different numbers (→ refines with `notes_append`, not `numbers_set`); no candidates (→ new); a candidate that is `merged` (→ CONFLICT handling); topic-only overlap (→ new); paraphrase with stronger evidence (→ same); somebody rejects a claim and offers none (→ disputes).

### 3.6 Support and contradictions

`value = floor(100 × (10 + F) / (20 + F + A))`: `F` and `A` add up the weights of the people for and against the card.

| Rule | | Allowed | Refused |
|---|---|---|---|
| `CNF-R1` | The value is the formula above, rounded down | F 10, A 0: 66 | 67 |
| `CNF-R2` | One more supporter never lowers the value, one more opponent never raises it | 66 to 75; 66 to 50 | 75 to 74 after a supporter |
| `CNF-R3` | A person counts once, on the side of the newest statement | for in 2024, against in 2026: against | on both sides; five times |
| `CNF-R4` | A card without a live quote has no value and is suspended | last quote withdrawn: none | 50 |
| `CNF-R5` | Later quotes or verdicts do not change the value of a past day; merges and `forget` may | 1 March 66, today 75, 1 March again 66 | 1 March 75 |
| `CNF-R6` | Contradictions move only open to explained, open to withdrawn, and back to open | explained to open | explained to withdrawn |
| `CNF-R7` | After a decision, a merge or a correction of a quote, a card shows at least the evidence of its strongest live quote for it, and of a card merged into it | `claimed`, then `backtested` as `same`: the card is `backtested` | it stays `claimed` |

The formula, the choices and their reasons: ADR-013; the tables: 01 §3.7; for people: `docs/support.md`. Every number shown comes from `support()` in `fsh/core/support.py`. `card_stats` counts quotes, people and sources and says nothing about how much they weigh.

- `kb card get <id> [--as-of D] [--why]` shows it, for a past day, and with the chain of every quote.
- `kb card quote <citation> --withdraw|--restore|--evidence L|--stance S --reason R` corrects one quote from today on.
- `fsh review list|decide --type contradiction`: an agent may decide; what the owner decided in a terminal, only the owner changes. A contradiction that is open for 14 days becomes a gap at the next `kb run start`.

---

## 4. Search (`fsh`)

### 4.1 Procedure

```
1. Transform the question into a Query Card (02 §7) → data/work/<run>/q.json
2. kb card search --query-card q.json --limit 30
3. Read results. Drop irrelevant ones. Group by claim. Note contradictions (support.against > 0 or card_stats.contradictions > 0 →
   kb card get <id> --links to read the other side).
4. If fewer than 3 relevant cards: try once more with a rewritten Query Card (broader terms, more aliases).
5. If the user needs more context, kb content search "<phrase>" --content <content_id> and kb content view around the cited segment.
6. Answer (format §4.2).
7. If the answer is weak: kb gap add --query "<question>" --query-card q.json --verdict no_answer|weak_answer|conflicting
```

### 4.2 Answer format

For each claim used:
```
• <claim in plain English>
  Who: <person names> (support: S of 100, N people for, K against) · Evidence: <evidence_level>
  Source: "<quote>" — <content title>, <url with timestamp, e.g. https://youtu.be/<id>?t=760>
  Contradicted by: <card ids / one-line summary> (if any)
```
Then a short synthesis. Support says how well this store backs a claim, not whether it is true. Never state a claim without a card behind it; if using general knowledge, say so.

URL with locator: YouTube `?t=<start_sec>`; Reddit comment permalink; page `#page=N` for PDFs; Discord message link `https://discord.com/channels/<guild>/<channel>/<message_id>`.

### 4.3 Graph and timeline (`fsh/core/graph.py`)

A view of the tables of 01 §2, with no table of its own (FSH-13). `docs/graph.md` has the kinds of edges for the reader.

- **An edge** is worked out from its rows and is the same from both ends. Only active cards, live quotes, and people of whom it is settled that they speak there. Whoever was merged, a person, a card or a term, is the one they lead to, and edges that fall together become one: their `n` add up and `since` is the earliest day. What was forgotten has no rows.
- **`related` and `contradicts`** have no direction: the lower card stands first. `agrees` and `disagrees` have none either; `disagrees` needs an *open* contradiction.
- **The order** is part of the answer: the node asked for, its neighbours, then what stands behind them; within each, the strongest edge first, then the lower id. `--limit` cuts at the end of this list, so every node that is left has its way to the first one. `total` is the count before the cut, exact up to 5,000; above it `total` is 5,000 and `more: true` stands beside it (the field is there only then). An edge has both of its nodes, and the same store gives the same answer.
- **A period** is about the day a quote was said, never about the day it was stored.
- **A timeline** is about what the store knew: a quote belongs to the month in which it began to count (`CNF-R5`), and `support` is `support()` of the last day of the month, in the current month of today.
- **Limits:** depth 2, 500 nodes. The target for two steps is 100 ms at size L (`bench/scale.py --check graph`) for a card, a person and a term. The busiest card, person and term are measured, too. What is cut away is counted without its edges and only until there are more than 5,000. The edge of a card to its term counts all its live quotes, and only a link in both directions, which counts 2, can be stronger. So of each term the edges to the 500 cards with the most quotes are enough to choose the nodes: any other card stands behind those 500, or another edge shows it, and then its edge to the term is read as well. To find the 500 all cards of the term are ranked. Nothing of it is stored or kept between two calls.

---

## 5. Person Matching (`fsh-people`)

### 5.1 Who is meant (`fsh/core/evidence.py`)

One pure function decides; the database (`fsh/core/persons.py`) and the score (06 §3.3) both ask it. Its input is a **mention**, one person as a source names them, and the people we know:

`{"content_id", "seq", "role", "name", "platform", "account_id", "handle", "affiliation", "registry": {"orcid", "openalex", "cik"}, "links": […]}`

`role` is `account`, `author`, `host`, `guest`, `filer` or `speaker`. A missing field is left out and never guessed. Readers fill in what the source states as data; the agent adds the speakers.

- **Proof:** the same account on the same platform (its id, or its handle where one side has no id); the same ORCID iD or company number (CIK); a page known to be the person's and the account that link to each other.
- **Hints** only order the review list: a page of the person links to the account 40; same OpenAlex author id 40; the account links to the person's page 20; equal full name 20, similar name 10; same employer 15; same co-author or show 10; same topics 5. The same topics alone open no question.
- **The OpenAlex author id** would be a proof if it were right for 98 % of set B. Counted: 480 of 500, 96.0 %. Its 40 points are a choice; the plan names none.
- **A contradiction:** proof for a second person, another ORCID iD or CIK, or an OpenAlex id that only somebody else has.

| Rule | | Allowed | Refused |
|---|---|---|---|
| `PPL-R1` | a mention links by itself only with proof for exactly one person and no contradiction | the same ORCID iD: linked | same name, employer and a link to the person's site (55 points): review |
| `PPL-R2` | "not the same person" holds until a human removes it; no later run links the two | removed in a terminal, then proposed again | a later run with new proof: review |
| `PPL-R3` | a new person with an existing name gets an own record; the first is not changed, and the caller sees the other one | `lee-oskarson`, `lee-oskarson-2` | the second overwrites the first |

`PPL-R4` to `PPL-R11` stand in §5.2. `logic.json` holds all of them word for word with their tests and planted faults. `kb person candidates` searches with the same function: score 1.0 is proof, any other is the points / 100.

### 5.2 What waits, and who decides

| Rule | | Allowed | Refused |
|---|---|---|---|
| `PPL-R4` | an agent's answer links no text, account or page to a person who had a record before it; such a link rests on proof or on an answer of the owner that still holds | an agent's `same` on each of the 4 ways: 0 links; the owner's: 1 | a text that is still linked after `reopen` |
| `PPL-R5` | an agent's answer that takes no effect is kept as one proposal, and its question waits for the owner | `same`, then `new` of another run: 1 proposal, the second is refused | 0 or 2 proposals; the question still `open` |
| `PPL-R6` | an agent's `new` takes effect exactly when the question is about a mention, no known person is tied to it and no earlier answer holds for it | equal name and employer, 35 points: an own record | an own record although the account links to the page of a known person |
| `PPL-R7` | what the owner types is stored as theirs, also when an agent gave the same answer | an agent's `new`, then the owner's: 2 decisions, 1 person | 1 decision; or 2 people |
| `PPL-R8` | n judged answers with k wrong show more than 95 % exactly when 20 · Σ(i ≤ k) C(n, i) · 19^(n − i) ≤ 20^n | 0 wrong of 59; 4 of 181 | 0 wrong of 58; 5 of 181 |
| `PPL-R9` | from 59 judged cases on the audit reads `PPL-R8` at the first 59 of an answer, from 181 on at the first 181, and at no other number | 0 wrong of the first 59, now 1 of 80: shown | 1 wrong of the first 59, now 1 of 93: shown |
| `PPL-R10` | no call of an agent takes away a tie of a known person (`evidence.tied`); only the owner does, in a terminal | the owner removes a link, 1 removed | an agent removes the link and then says `new`, 1 own record |
| `PPL-R11` | no call of an agent makes an own record for somebody whom the data tie to a known person (`evidence.tied`) | `person upsert` with a new name and an account that nobody has, 1 record | with an account that the page of a known person links to, 1 own record |

1. The agent collects who speaks: title ("ft.", "with", "interview", "×"), description, channel owner, self-introduction in the first segments ("I'm …", "my name is …"), host introductions ("today my guest is …"), byline, profile links. `kb person match` stores and matches it.
2. **Linked** with proof. **New:** no proof and no hints; a record is made only for somebody who states knowledge (would receive at least one citation) or owns a source being crawled. **The rest** is a question in the review list.
3. The agent answers a question with a ground, a reason and a quote (`references/review.md` of the skill), or leaves it to the owner (`owner`). `evidence.ALONE` names the answers that take effect without the owner: only `new`, and only as `PPL-R6` allows it. *Tied* (`evidence.tied`) is a known person for whom the data hold proof, a page link to or from the account, or the same OpenAlex author id; an equal name, employer, field or co-author does not tie, and neither does somebody whom the owner has refused. Everybody near is looked at, not only the ten who are shown. Any other answer of an agent is a proposal; `not-same` is one only about an appearance or a link.
4. What is typed in a terminal is `by: owner`; no option, pipe or setting makes an agent the owner. An agent answers only a question that is `open`. A new `same`, `new` or `no-person` of the owner takes the place of the one before; their `not-same` about somebody else stays beside it. A decision is about the account or the id, else about the name in its source, so the next text of the same account does not ask again. A question keeps the name that it was asked with (one without a name takes the first that comes), and new accounts, ids and links are added to it: else `reopen` and `not-same` would miss a text that gives only the old name. A later text with only the new name is a question of its own. When a later text states something that speaks against it, the question opens again, and then no agent's answer takes effect.
5. `reopen` (the owner alone) takes back every answer to the question and what it did: its texts are open again, their appearances wait, an account or id that only this decision gave goes, and so does a record that it made and nothing uses. What has proof links itself again. A handle, a name and a source change, and `forget` puts a question together anew from the texts that are left; so what a question and its texts say now does not find all that its answer did. Marks among the keys of the question do (`person_review_keys`; they hold ids and accounts, no words of a text, and go with the answer): `linked <mention>` and `confirmed <link|appearance> <id>` for what rests on the answer, `gave <platform> <handle>` or `gave <orcid|cik> <id>` for each account and id that the person has because of it. A link that rests on proof through such a text carries the mark, too. One answer carries each mark: what another answer that holds has linked stays. Where no answer is behind a tie, the texts that state it carry the mark (`mention_keys`, with `brought ` before it): when the owner gives such a text to somebody else or to nobody (`not-same`, `no-person`, `same` with another person), what it has brought goes with it in the same way. An answer that the owner gives once more to a question that says something else by now holds for what it says now: a text that only the earlier one explained waits. The reason of a confirmed appearance or link is not overwritten by an agent, because it says what it rests on.
6. Every other way to a link goes through the same door: `person alias add` with a platform, `person link add`, `person appearance add`, a `person_id` in `source upsert`, `person upsert --update` with a new account or id, the speaker of a card. Each needs proof or an answer of the owner; else it is `needs_review` and waits, with reason, quote and ground as a proposal.
7. `fsh persons review` asks the owner, in a terminal, what an agent has seen: questions they left open come last, then those with the most cards first, then mention, appearance, link, then the number. It shows no trace of an agent's answer before the owner's, and after it only one that differs. Each answer is stored with its `seconds`. `--answers '…'` stores what the owner answered on the page of the dashboard, in the same way and with the same word (15 §2.1).
8. `kb audit` counts under `people_review` for each model, answer and ground how many answers of agents the owner has judged there and how many were wrong. A case is a question that the owner has answered with other than `owner` there; the cases stand in the order of the owner's first answers; compared are the agent's last answer before it and the owner's last. Right is the same answer, about the same person after merges.
9. `person link remove`, `person appearance remove`, `person alias remove` with a platform and `person remove` of a person who has a link, an account, an appearance, a text, a source, an answer or a registry id are the owner's: a terminal and the typed word, as for `review decide`. An agent gets `CONFLICT` and nothing changes, the run neither. What the owner removes takes the answers along that gave it (`removed_at`), so that no later text brings it back without proof.
10. No writing call of an agent makes `evidence.tied` smaller. A confirmed link keeps platform, handle and evidence; a mention keeps its account, and another account of the same subject in one text is a mention of its own; an OpenAlex id is never dropped or replaced, and two spellings of a key count both; a question about a link hides no account that the person had before it. For an agent's `new` the matcher looks wider than for a link: at every text of the question that has no person yet, every handle that these have had, and every account to which a page of the person has linked since it was stored first. `person match --create` makes a record under the same condition.
11. The record of `person upsert`, and that of `new --record`, is asked about as a whole: each account that it names (`aliases`, `homepage`, `external_ids`; an address counts as the account whose page it is), its pages and its ids. Somebody tied: `CONFLICT` that names them, and nothing is stored, no other person of the file and no row for the call either; the check and the insert are one transaction. A record that names somebody who was forgotten is refused with `GONE` in both commands (`FGT-R1`). `--update` is refused in the same way when it would newly write a homepage or an OpenAlex id that ties the record to somebody else, else a bare record made first would get round the rule. Proof still answers `exists`, the same call again `unchanged`, and whoever the owner has refused about an account is not tied through it. The owner, asked in a terminal only when there is a tie, types the id that was sent and gets the record.

What agents answered before migration `017` stays: their links hold, and their "not the same person" still refuses a link, but no merge.

### 5.3 `person.schema.json`

```json
{
  "id": "example-guest", "canonical_name": "Example Guest", "moniker": "ExampleG",
  "bio": "Prop trader since 2012; runs a small-cap desk.", "avatar_url": null,
  "trading_style": "Small-cap momentum, defense-first risk", "primary_markets": "US equities",
  "verified_records": null, "visibility": "public",
  "aliases": [{"alias": "@exampleg", "platform": "x"}, {"alias": "Example Guest", "platform": ""}]
}
```
`visibility = 'private_source'` for people whose only appearances are in closed groups/servers (Discord, private Facebook groups, Telegram private chats).

### 5.4 Two records of one person

| Rule | | Allowed | Refused |
|---|---|---|---|
| `MRG-R1` | after a merge every row of A belongs to B and nothing else changed | 9 and 18 quotes: B has 27 | B has 26; C has one more |
| `MRG-R2` | undo gives back exactly the rows that moved | 9 back, 2 later ones stay with B | 11 or 8 back |
| `MRG-R3` | the same merge twice is one merge | same number, 0 rows moved | a second record |
| `MRG-R4` | a merge makes no circle | A into B, B into C: A leads to C | A into B, B into A |
| `MRG-R5` | an agent merges only with proof as `PPL-R1` defines it; everything else is for a human | the same ORCID iD | the same name |

Each merge has a number, and `person_merge_rows` holds the key of every row that it moved. `person_merge.MOVES` names the tables, and a test compares it with the schema. Where both people have the same row, the one of A stays with A and counts for B, because reading follows `merged_into`. The owner's "not the same person" between the two refuses the merge for everybody until it is taken back; an agent's, from before `PPL-R5`, refuses none. What a person holds only through an agent's `same` or `new`, or through a text that was linked by such facts alone, is no proof for `MRG-R5`: an agent could make its own. What the owner has decided is.

---

## 6. Speaker Attribution

Whisper and YouTube captions do not label speakers. The agent attributes segments while transforming.

1. Determine the cast from metadata (§5): owner, host, guests.
2. Solo content (one cast member) → everything is that person, confidence 0.95.
3. Interviews: questions and introductions → host; long first-person answers about their own trading → guest; use names in speech ("Thanks, Tim"), turn-taking, and topic continuity. Confidence 0.6–0.9.
4. Write attribution on the citation (`speaker`). Optionally record segment-level attribution for the whole chunk with `kb citation attribute` (later: `kb segment attribute` when diarization exists).
5. When `speaker_hint` (diarization) exists, map each `SPEAKER_n` to a person once per content and reuse it.
6. The link of the text to the speaker counts with proof or a decision (§5); until then the appearance is `needs_review`. The card is committed in any case.

Optional later: `fsh read podcast transcribe --diarize` (whisperX/pyannote) fills `speaker_hint`. Not required for v2.

---

## 7. Person Rulebooks (`fsh-answer`)

### 7.1 Procedure

```
1. kb person cards <person_id>            → active cards with citations by this person, grouped by category
2. For each category with ≥ 1 card: write a person_skill JSON (§7.2)
     - content_markdown: rules in the person's logic order (screen → entry → manage → exit → risk → review)
     - every rule lists its card ids; no timestamps; no rule without a card
     - mention contradictions inside the person's own cards explicitly
3. Write an 'overview' row: style, markets, horizon, core edge in 5-10 lines, links to the other categories
4. Write a 'checklists' row derived from the rules (pre-market, entry, in-trade, review)
5. kb skill upsert --file … --run R (validator: card ids exist, are active, and cite this person; no timestamps)
```

### 7.2 `person_skill.schema.json` (example)

```json
{
  "person_id": "example-swing-trader",
  "skill_name": "example-swing-trader-core",
  "category": "trade_management",
  "title": "Trade management: partials and moving-average trails",
  "summary": "Sells 1/4-1/3 into strength after 3-5 days, trails the rest with the 10-day (20-day for slower names).",
  "content_markdown": "## Rules\n1. After 3-5 days in a breakout position, sell 1/4-1/3. (cards 41)\n2. Trail the remainder; exit on the first daily close below the 10-day MA; use the 20-day for slower stocks. (cards 41, 58)\n",
  "rules": [
    {"rule": "After 3-5 days, sell 1/4-1/3 of a breakout position.", "card_ids": [41]},
    {"rule": "Exit the remainder on the first daily close below the 10-day MA (20-day for slower stocks).", "card_ids": [41, 58]}
  ]
}
```

### 7.3 When to rebuild

- After a mining run that gave a person ≥ 5 new citations.
- After any merge/retire/update touching the person's cards (skill `fsh-improve`).
- On request: `/finsocnet:strategy <person> --rebuild`.

### 7.4 Exploring rulebooks (`fsh-answer`)

| Command | Behaviour |
|---|---|
| `kb skill get <person> --render markdown` | full rulebook (overview first) |
| `kb skill get <person> --category trade_management` | one section |
| `kb person list` | persons with `person_stats` |
| compare (agent procedure) | `kb skill get` for each person on the same category; agent writes a side-by-side table and cites card ids |
