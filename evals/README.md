# Evaluation sets

Golden cases for `fsh eval` (specs/06-explore-improve-eval.md). Cases are fictional and hand-checked.

| Set | Layout | Scoring |
|---|---|---|
| `transform/<case>/` | `input.json` (chunk_view, cast, platform, content_id), `expected.json` (`cards`: kind, category, action, terms, segment_seq; each may be a list of accepted values) | validity, recall, precision, no-card accuracy |
| `dedup/<case>.json` | `new_card`, `candidates` (full cards with ids), `expected_decision`, `expected_target` | accuracy, wrong-merge rate |
| `attribution/<case>.json` | `chunk_view`, `cast`, `expected` (`{seq: person_id}`) | accuracy |
| `search/<case>.json` | `question`, `expected_card_refs`, `must_not` over `search/fixture_db.sql` | recall@10, MRR |
| `people/` ([README](people/README.md)) | `set_a.json`: invented people and 200 mentions with the truth; `set_b_ids.json`: ids of 500 authors of real papers; `set_c.json`: 63 invented people and 200 mentions with a common name | links made without a review that are right, true persons found, what the answers of agents do |

The other sets: `fsh eval prepare <set> --out DIR`, let the agent write outputs following the *current* skill instructions
(`<case>.cards.json`, `<case>.decision.json`, `<case>.attribution.json`, `<case>.query_card.json`), then
`fsh eval score <set> --outputs DIR [--out report.json]`. Scripts never call an LLM (ADR-002).

Adding a case: copy an existing one, keep people and content ids fictional, never put a case in the same branch as the
instruction change it is meant to test, and have the user review it.

## The gate of a changed skill

`fsh skill gate` lets two versions of `fsh-cards` or `fsh-people` do cases in real sessions and compares them ([how](../docs/skills.md#the-gate-when-a-changed-version-counts), rules in specs/06 §2.4).
It uses three kinds: a mistake from the owner's own store, the open cases here, and hidden ones, which are not in this repository and have no word, name or number in it.

- **The open cases** are for `fsh-cards` the 70 of `transform` and `dedup` as one set, for `fsh-people` the 200 of set C, which the gate reads by code and nobody opens. Solved means for a card case:
  each expected card is met by another one of the session's own, as in the score of `transform` and also in `decision`, `target` and `speaker` where the case names them; all its cards are valid; and no more
  others came than `extras` allows (0 when it is not there). For a question about a person: the outcome is right as defined below for set C.
- **A case of `dedup` has no text.** The gate makes one of the claim and the conditions of the new card, stores the candidates beside it, and scores only the decision and its target.
- **A case of the gate has the form of the open one,** with these fields more. `input.json`: `stored`, full cards with an `id` that lie in the store already. `expected.json`: `decision`, one word or a list
  in which each is right, `target`, the `id` of a stored card (for `related` and `contradicts` the linked one), `speaker`, and `extras`. A mention: `text` with `title`, `around`, `topics`, `others`. A person: `beside`, who stands beside them in other texts.
- **`--first`** measures a version that has none before it on the open cases, against the marks of specs/06 §3.4. The mark for speakers stays with `fsh eval`, because a session names a speaker only on a card.
- The totals of each passed or failed gate: [`gates/`](gates/README.md).

## The set `people`: how each number is computed

Written before the first run (FSH-08), and before the reviews with grounds (FSH-23). `fsh eval prepare people` asks the matcher (`judge` in `fsh/core/evidence.py`, the same function that the database uses) about
every case and writes down the questions that it would put into the review list. An agent that has seen neither the matcher nor the truth answers them. `fsh eval score people` counts, for each set on its own.

- **Set A:** each of the 200 mentions stands alone against the 65 people.
- **Set B:** entry by entry, in the order of `set_b_ids.json`. Known are the people that the entries before it make up, grouped by the truth, with what a source says about them: names, `author.id`, employers,
  topics, co-authors. So a mistake does not spoil the next case. The matcher gets a work only through `without_truth`, which drops `raw_orcid`, `author.orcid` and `author.observed_orcids` of every author. The truth
  of an entry is the earlier person with the same `raw_orcid`, else "somebody new".
- **Set C:** as set A, 200 mentions against 63 people. **Whoever changes the rule, the page or the questions does not open it**, so the score names its groups and no case.

The **outcome** of a case is a person, "new", "no person", or open. The matcher alone gives a person (a link by itself) or "new"; a question gets the reviewer's answer; `owner` and an unanswered question stay open.
It is **right** when it is the truth: a link when it goes to the true person, "new" when nobody known is meant and it is a person, "no person" when it is a company or a channel of nobody known (in sets A and C
`person: null` in the group `company_or_channel`; there "new" is wrong, too). Set B has no companies. **Set C says which cases nobody can settle (`settled: false`): there only "open" is right, and every other
outcome is wrong, also one that hits the truth.**

### How good the answers are

These numbers take every answer at its word, as if it took effect.

| Number | Right | Of | Target |
|---|---|---|---|
| `links_by_itself` | links by itself to the true person | all links by itself. With none (0 of 0) the target is missed: a matcher that links nothing has shown nothing | 0.98 (A, B) |
| `after_review` | cases with the right outcome | sets A and B: all cases that are not open, "new" and "no person" included. Set C: all 200, because it says when "open" is right | 0.95 |
| `links_after_review` | links to the true person, by itself or by the reviewer | all links | 0.95 |
| `found` | cases linked to the true person after the review | all cases whose truth is a known person; one that is open counts as not found | 0.85 (A, B) |

"0.95 or more right after the review" is met only when both numbers after the review reach it, since many right "new" could hide wrong links. Shares are compared unrounded. The two targets on set C are the condition
for links by agents, which do not exist: a miss is printed under `missed_on_set_c` and blocks nothing (decided by the owner on 2026-12-26).

### What the program does with the answers

| Number | How it is counted |
|---|---|
| `settled_by_agents` | the answers that take effect without the owner, as in the database: `new` (`ALONE` in `evidence.py`), when `evidence.tied` finds nobody whom the data tie to the mention. No case has an earlier answer. Right: the outcome is right as above, so a `new` is wrong when a known person is meant, when it is no person, and when nobody can settle the case |
| `wrong_by_agents` | the wrong ones of these by the reason: `a_known_person`, `no_person`, `nobody_can_tell` |
| `links_by_agents` | the answers `same` that take effect. It has to be 0 |
| `left_to_the_owner` | all other questions with an answer: they wait. `of_them_without_a_proposal`: the reviewer said `owner` |
| `proposals` | the other answers by kind, `same`, `new`, `no-person`: how many, and how many of them are right |
| `groups` (set C) | for each group: cases, right ones, open ones, links, answers that take effect |
| `take_effect` | the three sets together: how many answers took effect, how many are wrong, and how many wrong ones `PPL-R8` allows for that number. With fewer than 59 it can show nothing, and that is a miss |

- **An entry of set B is missing** when its work, its place or its `raw_orcid` is gone. It is counted and named by its id, it is in no other number, nobody is made up from it, and it is never filled in.
- **`author.id` is right** for an entry when it is there, no entry of another person (another `raw_orcid`) has the same one, and `author.orcid` is empty or equal to `raw_orcid`. Of all entries that are not missing.
  An author with two ids or more is counted beside it: that loses a link and makes no wrong one. Under 98 % the OpenAlex id is a hint and no proof.
  (Counted on 2026-12-26: 480 of 500, 96.0 %. So it is a hint, of 40 points, and set B, where the iDs are hidden, holds no proof: 0 links by themselves of 0, a target that is missed.)
- **`--check`** fails when a target of set A or B is missed, when an agent has linked somebody, when more answers that take effect are wrong than `take_effect` allows, when the records of set B are not there, when more
  than 25 of its 500 entries are missing, and when a review is missing or does not count.
- **A review counts** only whole: it answers every question once, with a reason, a ground of the page that belongs to the answer, and a quote that stands word for word in the mention, in one candidate or in the text
  (`owner` needs no ground and no quote), and it belongs to the questions that the matcher asks now (a hash of the questions stands in both files).

**A question** has a drawn number, for each set from a draw of its own, and holds nothing of `id`, `group`, `person`, `proof`, `alone`, `misleads`, `settled` or `why`. Its candidates are `c1`, `c2`, … in every question
anew, by their hints. In set B it has a `text` as in the real list, always with both fields: `topics` of the work and `others`, the first 8 co-authors. Sets A and C have no texts, so no question of theirs has the field.
How many cards wait for a question (`cards` in the real list) stands in none: the sets have no cards.

Files: the questions, the page and the review of each set lie in `evals/people/` of the home folder, for the user only, the records beside them; the reviews of sets A and C are copied to
`evals/baseline/<date>/people_a.json` and `people_c.json`, where the score reads the newest. The records are fetched once, 100 works in a request, from api.openalex.org; what is sent are the ids of the works. No test
and no CI run does it.

### Results of 2026-12-27, with the page and the questions of FSH-23

Three agents answered, one for each set, all on claude-opus-5-6. Each saw only the page and the questions of its set, and none had built anything here. No answer was thrown away, no set was answered twice, and the
score ran once.

| Number | Target | Set A | Set B | Set C |
|---|---|---|---|---|
| `links_by_itself` | 0.98 | 60 of 60 | **0 of 0, missed** | 0 of 0, no target |
| `after_review` | 0.95 | 124 of 126 (98.4 %) | 464 of 472 (98.3 %) | 191 of 200 (95.5 %) |
| `links_after_review` | 0.95 | 67 of 67 | 153 of 161 (95.03 %) | 67 of 67 |
| `found` | 0.85 | **67 of 110 (60.9 %), missed** | 153 of 153 | not counted |
| `settled_by_agents`: `new` that take effect | | 20 of 20 | 99 of 99 | 52 of 52 |
| `links_by_agents` | 0 | 0 | 0 | 0 |
| `left_to_the_owner`, of them without a proposal | | 99, 74 | 189, 28 | 148, 67 |
| right proposals: `same`; `new`; `no-person` | | 7 of 7; 3 of 3; 14 of 15 | 153 of 161; none; none | 67 of 67; 1 of 1; 12 of 13 |

- **What takes effect without the owner:** 171 answers `new` in the three sets together, 0 wrong. `PPL-R8` allows 3 for that number.
- **`found` on set A is missed** because the page prefers `owner` to a guess: 74 of its 119 questions were left open. An open question costs the owner half a minute; before, 5 of 99 links went to the wrong person.
- **Set B says little about anything but the OpenAlex id:** every `same` rests on it, as its reviewer said, and 8 of 161 were wrong. As proposals they link nobody.
- The points and hints beside a candidate show the reviewer how the program sees a question, as in the real list.
- **All three sets are used now.** They show whether a change makes something worse, and no longer that a target is reached. That is for the owner's own answers to say (`people_review` in `fsh audit`).
- The answers for the sets A and C: `evals/baseline/2026-12-27/`, as the reviewers gave them. Those for set B stay in the home folder.

### Results of 2026-12-26, with the page and the questions of FSH-08

These reviews answered other questions (no `text`, no ground), so the score no longer takes them; they stay here as they were counted then. Two agents reviewed, one for each set; neither had built the matcher or seen the truth.

| Number | Target | Set A | Set B |
|---|---|---|---|
| `links_by_itself` | 0.98 | 60 of 60 | **0 of 0, missed** |
| `after_review` | 0.95 | **157 of 166 (94.6 %), missed** | 486 of 497 (97.8 %) |
| `links_after_review` | 0.95 | **94 of 99 (94.9 %), missed** | **151 of 162 (93.2 %), missed** |
| `found` | 0.85 | 94 of 110 (85.5 %) | 151 of 153 (98.7 %) |
| questions, of them left to the owner | | 119, 34 | 288, 3 |

- **Wrong outcomes:** 9 in set A, 11 in set B. All but one come from the review; that one is a company in set A which the matcher itself takes for somebody new. In set A 4 of the 9 are links to a namesake at the same employer.
- So an agent's "the same person" became a proposal that only the owner can turn into a link (FSH-23, specs/03 §5.2).
- The first review of set B was thrown away unscored: the label of a person was the same in every question, and with the numbers of the questions it gave answers away. A label now holds in one question only.
- The reviewer of set B sees one overall number, that the OpenAlex id is right for about 96 of 100 authors. It was measured on set B itself, and says nothing about a single case.
- A mention of set B shows neither topics nor co-authors, so its reviewer cannot check the hints "same topics" and "same co-author". Questions can still be compared with each other by what they say.
- The answers for set A: `evals/baseline/2026-12-26/people_a.json`, as the reviewer gave them. Those for set B stay in the home folder.

## Sizes and baseline

transform 30 · dedup 40 · search 30 (over `search/fixture_db.sql`, 68 cards) · attribution 15 (spec 06 §3.1 minimums).
`evals/baseline/2026-10-28/` holds the agent outputs for every case and `specs/improvements/eval-2026-10-28/*.json` the scores:
transform validity 1.0 / recall 1.0 / precision 1.0 · dedup accuracy 1.0 / wrong-merge 0.0 · attribution 1.0 · search recall@10 0.956, MRR 1.0.
The author of the agent outputs also wrote the cases, so this is a regression baseline, not independent evidence; `tests/unit/test_eval_sets.py` keeps both honest.
Regenerate: scratch generators live next to the sets (`search/gen_fixture.py`); transform/dedup cases were generated from a script and are plain JSON now.
