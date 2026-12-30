# 06 — Exploration, Self-Improvement and Evaluation

Search finds gaps, exploration fills them (skill `fsh-read`), evaluation measures quality, and the skill `fsh-improve` turns lessons into better data. Better instructions are a change of fsh, by a pull request.

---

## 1. `fsh-read`

### 1.1 Responsibilities

- Own the exploration frontier (`explore_queue`).
- Turn gaps, mentions, history and crosslinks into queue items with a priority and a reason.
- Pick the next items, read each with the reader that fits, and start a session for the cards.
- Keep sources fresh (`source_refresh`).

### 1.2 Commands used

`kb queue add|next|update|list`, `kb gap list|update`, `kb history pending|mark`, `kb source list|cursor`, `kb content list --status new`, platform `search/profile/list/fetch`.

### 1.3 Which reader takes an address (`fsh/core/dispatch.py`)

| URL / target pattern | Source · verb |
|---|---|
| `youtube.com/watch`, `youtu.be/`, `youtube.com/shorts/`, `youtube.com/live/` | youtube · fetch |
| `youtube.com/@…`, `/channel/UC…`, `/c/…` | youtube · profile, then list |
| `x.com/<h>/status/<id>`, `twitter.com/…/status/…` | x · fetch |
| `x.com/<h>` | x · profile, list |
| `reddit.com/r/<s>/comments/<id>` | reddit · fetch |
| `reddit.com/r/<s>`, `reddit.com/user/<u>` | reddit · profile, list |
| `medium.com/…` with 12-hex suffix | medium · fetch |
| `*.substack.com/p/…` or custom domain with `/p/` and Substack markers | substack · fetch |
| `discord.com/channels/…`, `discord.gg/…` | discord |
| `t.me/<c>`, `t.me/s/<c>` | telegram |
| `*.stackexchange.com/questions/…`, `stackoverflow.com/questions/…` | stackexchange · fetch |
| host in `config/forums.yaml` | forum |
| `tradingview.com/chart/…` (ideas), `/script/…` | tradingview · fetch |
| `facebook.com/groups/…`, `fb.com/…` | facebook |
| `sec.gov/…` | sec |
| `arxiv.org/abs|pdf/…` | arxiv · fetch |
| `ssrn.com/abstract=…`, `doi.org/…`, `openalex.org/…` | openalex · fetch |
| `github.com/<o>/<r>` | github |
| `bsky.app/profile/…` | bluesky |
| podcast feed URL / `podcasts.apple.com/…` | podcast |
| `news.ycombinator.com/item?id=…` | hackernews · fetch |
| URL ending `.pdf`, `.epub`, `.docx` | document · fetch |
| any other URL | page · discover, then fetch |
| `target_kind = query` | fsh-read: the agent searches the open sources that fit → enqueue results |
| `target_kind = person` | profile on every known open platform of the person |
| `target_kind = book` | fsh-read: an edition the user gives or its publisher offers → document |

### 1.4 Explore step (agent procedure)

```
1. kb run start --skill fsh-read --goal "explore step"
2. kb queue next --limit 5 --run R             (each item is a lease of 30 minutes, renewed by every write of the run: 01 §3.4)
3. For each item:
   a. choose the reader (`kb queue next` names it)
   b. run it (profile/list/fetch/search as the item's action says), with --ingest for fetch
   c. results:
        fetch      → content stored → `fsh agent cards <id>` now (03 §1), or leave status=new for `fsh agent run`
        list       → enqueue unknown items (agent filters obviously irrelevant ones, but records them as 'skipped'
                     rather than dropping them, so the decision is visible)
        profile    → kb source upsert; the owner ( `person appearance add`; without proof it waits for the user, 03 §5.2); enqueue crawl of the source if relevant
        search     → enqueue results the agent judges promising (priority by relevance)
   d. kb queue update <id> --status done|failed|deferred [--retry-after S] --run R   (CONFLICT: another run has the item by now)
4. Error handling: exit 3 → stop the platform, tell the user (04); exit 4 → deferred with retry_after; exit 5 → failed; exit 7 → `fsh browser doctor`
5. kb run end
```

### 1.5 Priority guidance (agent-assigned, 0..1)

| Situation | Priority |
|---|---|
| user request (`origin=user`) | 0.95 |
| open gap asked ≥ 2 times | 0.85 |
| open gap | 0.75 |
| new content from a person with high consensus (≥ 10 cards cited by others too) | 0.7 |
| person newly mentioned by a known person as a mentor/influence | 0.65 |
| book or paper cited by a known person | 0.6 |
| crosslinked platform of a known person | 0.55 |
| history entry pointing to a creator/source page | 0.5 |
| generic search result | 0.3–0.5 |
| source refresh (new uploads since cursor) | 0.4 |

### 1.6 Seeds

- **User:** `fsh explore add <url|handle|query|person> [--priority]` → `origin=user`.
- **Gaps:** for each open gap the agent writes 1–3 search queries (web/Google/platform search), marks the gap `exploring`, and links queue items with `origin_ref = gap:<id>`. After each exploration batch, the agent re-runs the gap's Query Card; if it now finds good cards → `kb gap update --status filled --filled-by …`.
- **History:** `kb history pending --limit 200` → the agent triages in bulk (creator pages, trading communities, articles → `queued` with a queue item; others → `not_relevant`). Nothing is deleted.
- **Mentions** from the miner (03 §1.1 step 6).
- **Crosslinks:** profile bios and description links of known persons.
- **Source refresh:** a scheduled run lists every `active` source whose `last_crawled_at` is older than its refresh interval (24 h for social, 168 h for blogs and forums) with `--enqueue`.

### 1.7 Scheduling

Harness-specific; examples:
- Claude Code: `/loop 30m /finsocnet:explore-step` or a scheduled routine.
- Cron on the remote host invoking the harness CLI in non-interactive mode with the prompt "Do one step through the queue of fsh".
The skill must be safe to run repeatedly and concurrently (`queue next` and `content claim` give each item to one run at a time and take it back 30 minutes after that run's last write: 01 §3.4).

---

## 2. `fsh-improve`

### 2.1 Inputs (signals)

| Signal | Query |
|---|---|
| failed or partial runs | `kb run list --since 7d` (outcome ≠ success) |
| open lessons | `kb lesson list --status open` |
| user feedback | `kb feedback list --status open` |
| weak/no-answer gaps | `kb gap list --status open` |
| contradictions nobody decided | `fsh review list --type contradiction` |
| wrong cards of the last sample, broken steps, paused sources, stopped versions | `fsh improve status`, `fsh improve next` (§2.5) |
| dedup disagreements | re-dedup sweep (§2.3) → `kb decision list --reviewed overturned` |
| validation error patterns | runs' `errors_json` grouped by code |
| vocabulary health | near-duplicate terms (same label after normalization; alias owned by two terms), unused terms (> 90 days, 0 cards), heavily used aliases missing from vocabulary (alias strings frequent in cards' `aliases_json` but absent from `vocabulary.aliases_json`) |
| eval results | `fsh eval run --all` (§3) |

### 2.2 Actions

| Kind | Allowed changes | How |
|---|---|---|
| `data_fix` | merge/split/retire/update cards, take back or correct a quote, decide a contradiction, fix citations' attribution, merge persons | `kb card merge|retire|update`, `kb card quote`, `fsh review decide --type contradiction`, `kb citation attribute`, `kb person merge`; each with `--reason` referencing the lesson/feedback id; reversible through `card_history` |
| `vocabulary` | add aliases, add terms, set `broader`, merge duplicate terms | `kb vocab add|update|merge` |
| `few_shot`, `instruction`, `script_bug`, `platform_change` | none: the lesson says what should change | `kb lesson add`; the change itself is work on fsh (§2.4) |

### 2.3 Re-dedup sweep

1. Sample N = 30 recent `dedup_decisions` (stratified by decision type).
2. For each, rebuild the input (new card + candidate cards as they were — from `new_card_json` and `card_history` snapshots) and decide again **without looking at the stored decision**.
3. Compare. Agreement → `kb decision review <id> --verdict agreed`. Disagreement → think again with both rationales; if the new decision is better → `overturned` + `data_fix` (e.g. merge or split) + a lesson; if the old one stands → `agreed`.
4. Agreement rate is reported in the run stats; < 85% → lesson of kind `few_shot` for `fsh-cards`.

### 2.4 From a lesson to a change (instructions, examples, code)

This is work on fsh and not on somebody's store, so it stands in `.agents/skills/fsh-contributing/changing-a-skill.md`. A changed page of a session reaches a store only when its owner activates it, or with the record of a passed gate (04 §9.1).

```
1. git switch -c self-improve/<YYYYMMDD>-<topic>
2. fsh eval run --all --out data/work/<run>/eval_before.json        (on the current instructions)
3. make the change (one topic per branch)
4. fsh eval run --all --out data/work/<run>/eval_after.json
5. a page of a session of `fsh-cards` or `fsh-people`: the owner runs `fsh skill gate <skill> --mistake <n>`; it counts only when it repairs
   a mistake that the owner has marked, falls by at most 2.0 points on the open cases, and is not worse on the hidden ones (below).
   The branch holds the record. Every other change: accept only if the target set improves and no other set drops by more than 2 points
6. write specs/improvements/<YYYYMMDD>-<topic>.md: lesson ids, change summary, before/after table
7. commit; kb lesson update <ids> --status proposed --ref <branch>
8. tell the user the branch name and the before/after table; never merge yourself
```
Never edit eval golden cases in the same branch as the instructions they test.

**The gate** (`fsh/core/gate.py`, `fsh/core/mistakes.py`, sessions from `fsh/agent/trial.py`) compares the pages on the disk with the active version. Only the owner starts it, in a terminal of their own. It goes on to the next part only when the one before has passed: the mistake, the open cases, one use of the hidden cases.

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `GAT-R2` | No other test set falls by more than 2.0 points. After a larger fall both versions do the open cases twice more, and the mean of the three runs counts | 84.0 to 82.0 | 84.0 to 81.9 |
| `GAT-R3` | One version of the hidden cases is used at most 10 times | use 10 | use 11 |
| `GAT-R4` | The run that changed the skill does not do or judge the hidden cases | run 12 changes, 13 does them | run 12 does both |
| `GAT-R6` | A changed version passes only when `100 · (losses − wins) ≤ cases` on the hidden cases, all uses of the same two versions added up, and all its cards are valid | 188 cases, 3 losses to 2 wins; 370 cases, 4 to 1 | 188 cases, 3 to 1; 370 cases, 5 to 1 |
| `GAT-R7` | A changed version passes only when `50 · (uses · first − solved) ≤ cases`; `first` is what the active version solved in the first finished use of this set with this program and model | 188 cases, first 184, now 181 | 188 cases, first 184, now 180 |
| `GAT-R8` | A changed version passes only when it repairs a mistake: of 9 runs each that came to their end, the active version solves it in at most 2 and the changed one in at least 7 | 2 of 9, then 7 of 9 | 3 of 9, then 9 of 9; 0 of 9, then 6 of 9 |
| `GAT-R9` | A mistake is an answer of an agent that the owner has marked wrong, with a key from the owner that the wrong answer does not meet | 1 mark of the owner, and a key that the wrong card misses | 0 marks of the owner and 1 of the judge; a key that the wrong card meets |
| `GAT-R10` | For one changed version at most 3 mistakes are run, each once; the next one only when the active version has solved the last one 3 times or more | active version 5 of 9, then 3 of 9; the third mistake is run | a fourth; a second one after 2 of 9 and 6 of 9; 9 new runs of the same one |
| `CAS-R1` | Of the hidden cases only totals leave `FSH_SEALED_DIR`: no word, name or single result of a case stands in an answer, a log, a record, the store or a file afterwards | `"wins": 9, "losses": 2` | the folder name of a lost case in a warning |
| `CAS-R2` | Of a mistake only its number, its cause and its counts leave the owner's terminal and store, except in the sessions that run it | `"mistake": {"runs": 9, "old": 1, "new": 8}` | a word of the key in the record; the text in a store that a broken run leaves behind |

- **Everything is counted in whole numbers,** the mean of three runs too: nothing is rounded before it is compared.
- **A session came to its end** when it said `done`, also without a card, or when its calls or its time were used up. Any other one broke off: it says nothing and is started again. When that happens twice in a row the gate stops, and the same command goes on where it stopped.
- **A loss** is a hidden case that only the active version solves, a win one that only the changed version solves. Both do them in fresh sessions, in one random order for a use. Cases are never run again alone; another use does the whole set.
- **Two gates at once** are two uses. `uses.json` is written whole, to a new file that then takes its place, under a lock that is held for moments. `uses.lock` says how many entries stood there last, so a file that is gone or was cut does not read as "no use". A gate that lives holds a lock on `gate-<number>.lock`; a use whose gate holds none has broken off.
- **The key of a card** says one of these about the cards at the same segment: there is none; it names this speaker, or none; at least one holds all the words `with`, and none holds a word of `without`. Words are compared whole, without capitals, and in one Unicode form (NFC). Where words are asked for or forbidden, a session without a card has repaired nothing.
- **The name of a mistake in `uses.json`** is random and stands beside it in the owner's store. After `fsh forget` nobody can tell which one it was: the name stays counted, and the same mistake named again is another one.
- **A result of the open cases** that is kept (`open.json`, in the folder of the sessions, numbers only) counts only for the same pages, program, model and set, and when it is undamaged. Else the cases are run again.
- **The record** (`evals/gates/`, [form](../evals/gates/README.md)) lets a draft become active, and nothing else: see 04 §9.1.

### 2.5 Samples, stop, take-back, pauses (`fsh/core/drift.py`, `fsh/commands/improve.py`, sessions from `fsh/agent/judge.py`)

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `SMP-R1` | A sample is drawn by fsh, each new card of the version with the same chance, and stored before anybody sees a card of it; no call of an agent changes it | asked twice: the same 20 | a second draw after a look; a card left out by a call |
| `SMP-R2` | Whoever judges a card sees neither who or what made it nor the answer of the other judge before their own | two cards that differ only in version, model and run: the same words | the version, or the agent's answer, in the owner's list |
| `SMP-R3` | An agent's answer counts only while agent and owner agree on at least 90 % of the last 50 cards that both have judged (10 at least); the owner's always counts | 45 of 50 | 44 of 50; 9 cards judged by both |
| `DRF-R1` | A version is frozen when, over its last 100 judged cards (20 at least), the upper end of the 95 % Wilson interval is below 0.90 | 16 of 20 right (0.919): goes on | 15 of 20 (0.888) stores a card |
| `DRF-R2` | Take-back suspends exactly the cards without a quote from another version; undo restores them | 20 suspended, 5 with a second source stay | one of the 5 suspended |
| `DRF-R3` | A source is paused after 20 contents in a row without a new card | content 20 pauses it | content 21 is read by itself |

- **The draw** is stored in the transaction that makes it, with the 20 cards and which of them the owner gets. It is due with 100 new cards since the last sample of the version, or when 7 days are over since the later of the last sample and the day the version came into use, and at least one card is there. It takes from every new card since, also a merged, retired or suspended one, or all when there are fewer than 20. `fsh agent run`, `fsh improve judge` and the end of a card session draw; a reading command never does. The numbers of the cards are drawn, too, so they say nothing of age or sample. A week begins on Monday at 0:00 UTC; the owner gets at most 10 cards in one, and 5 people whom agents have settled alone as new before it (`sample_questions`).
- **Blind.** `drift.shown` is what the owner gets: the card as it was made, its quote, the speaker, the text, the day it was said, and the mark (C19). `drift.passage` is what a session gets (C20): no number of a card in the store either. Neither holds the version, the model, the run, the day of the draw or an answer. Numbers that are for reading leave out what a session has said of a card as long as the owner has yet to judge it.
- **The answers** are rows of `sample_answers`, and none is ever changed. Of each judge the last one about a card counts, and it counts at its own place in the order. `unclear` counts as not right. Where both have judged, the owner's counts.
- **The look** at the version comes after each answer, in its transaction, whoever gives it: at the version that made the card and at the active one, because an answer of the owner can let the answers of agents begin or cease to count. A stop makes the version `frozen` (04 §9.1). When the owner activates it again, `judged_from` keeps the number of the last answer until then, and only later ones count. `fsh-people` is watched by the answers of the owner to what an agent has settled as new; when it is frozen, its sessions go on, and all that they say is a proposal.
- **The take-back** is one transaction: the live quotes of the version are withdrawn, the cards that have no other live quote are suspended by the same function as for every withdrawn quote (`CNF-R4`), and the version is frozen. `take_backs` and `take_back_rows` hold what was changed; the undo brings back these rows and no other, and only where nobody has decided since. The numbers that the owner reads before they type the name are compared again inside the transaction. For the steps of a site (`fsh-read/<site>:<version>`) nothing is frozen: when they are in use they count as broken.
- **The log of the texts** (`worked_texts`) is written when a card session has ended a text. A copy and a failure write none; a text that is read once more writes one only when it has brought a new card. A source, or on a site its author, is paused with the 20th text in a row without one. What works by itself passes a paused source over; a text that somebody asks for by its address is read, and the source stays paused. `fsh improve resume` (the owner, or an agent outside a session) ends it, and the row says who.
- **Learning again** (LAY-R2) is tried by the loop at most once in 24 hours for each site; `learn_tries` is written before the session begins.
- **`forget`** takes the row of the card in its sample away, with the answers. No version is looked at for that.

### 2.6 Run cadence

- After every 20 mining runs or daily, whichever comes first (scheduled like the explorer).
- On demand: `/finsocnet:improve`.

---

## 3. Evaluation (`evals/`, `fsh eval`)

### 3.1 Layout

```
evals/
  transform/<case_id>/input.json         # {content_id?, chunk_view: "…", cast: […], platform}
  transform/<case_id>/expected.json      # expected cards (partial match rules below)
  dedup/<case_id>.json                   # {new_card, candidates: [cards], expected_decision, expected_target?}
  search/<case_id>.json                  # {question, expected_card_refs: [...], must_not: [...]} over evals/search/fixture_db.sql
  attribution/<case_id>.json             # {chunk_view, cast, expected: {seq: person_id}}
  people/set_a.json, set_b_ids.json, set_c.json  # who is meant: twice 200 invented mentions with the truth; ids of 500 authors of real papers
  README.md                              # how to add cases, and how each number of `people` is computed
```
Minimum sizes before Phase 5 is done: transform 30, dedup 40, search 30, attribution 15. Cases are hand-checked by the user (golden).

`evals/search/fixture_db.sql` creates a small DB (≈ 300 cards with citations and vocabulary) so search evals are independent of the live DB. Card references in search cases use stable `fixture_key`s stored in the fixture cards' `notes`.

### 3.2 Running

```
fsh eval prepare <set> --out data/work/<run>/eval_inputs/      # writes one input file per case
# the harness agent produces outputs following the CURRENT skill instructions:
#   transform → <case>.cards.json, dedup → <case>.decision.json, search → <case>.query_card.json (+ its chosen card ids),
#   attribution → <case>.attribution.json
fsh eval score <set> --outputs data/work/<run>/eval_outputs/ [--out report.json]
fsh eval run --all        # convenience: prints the prepare → produce → score steps for the agent to follow
```
`eval` scripts never call an LLM (ADR-002); the agent produces outputs, scripts score them.

`fsh eval prepare people` needs no `--out`: it fetches the works of set B once (their ids go to api.openalex.org, nothing else), and writes the questions of the three sets, each with the page for reviewers, to `evals/` in the home folder, readable by the user only. An agent that has seen neither the matcher nor the truth answers. The answers of the sets A and C are kept in `evals/baseline/<date>/people_a.json` and `people_c.json`, those of set B never leave the home folder. Whoever changes the rule, the page or the questions does not open set C. `fsh eval score people --check` fails when a target is missed, or when the records or a review are not there.

### 3.3 Scoring (deterministic)

| Set | Metric | Definition |
|---|---|---|
| transform | card recall / precision | expected card matched when `kind`, `category`, `action` equal and ≥ 60% of expected `terms` present and quote overlaps the expected segment; unmatched produced cards count against precision |
| transform | validity | % of produced cards passing `kb card validate` (target 100%) |
| transform | no-card accuracy | cases expecting `[]` that produced `[]` |
| dedup | accuracy | decision equals expected (and target equals when given) |
| dedup | wrong-merge rate | expected `new/related/contradicts` but produced `same/refines` (most important; target < 3%) |
| search | recall@10, MRR | over expected card refs using `kb card search` with the produced Query Card, plus the agent's final selection |
| attribution | accuracy | per segment with an expected speaker |
| people | links by itself right; right after the review; found; `new` of agents that take effect | for each of the sets A, B and C: `evals/README.md` |

Reports: `{set, n, metrics, failures: [{case, reason}]}`. `kb lesson add` is created automatically by the agent for each failure cluster.

### 3.4 Targets (v2 acceptance)

| Metric | Target |
|---|---|
| transform validity | 100% |
| transform recall | ≥ 0.80 |
| transform precision | ≥ 0.75 |
| dedup accuracy | ≥ 0.85 |
| dedup wrong-merge rate | ≤ 0.03 |
| search recall@10 | ≥ 0.80 (ADR-001 revisit threshold) |
| attribution accuracy | ≥ 0.85 |
| people: links by itself right / right after the review / true persons found | ≥ 0.98 / ≥ 0.95 / ≥ 0.85, each for set A and set B |
| people: links by an agent's answer / wrong `new` that take effect, the three sets together | 0 / not more than `PPL-R8` allows (03 §5.2) |
