# People and pictures

Knowledge belongs to **people**, not channels. A person has one canonical record; handles on many platforms are aliases; every citation says who said it and in which role.

## Who counts, and discovering them first

A person is anyone who publishes knowledge about markets or economics: **traders, portfolio managers, investors, CEOs and founders, economists, central bankers and regulators, professors and researchers, analysts, strategists, authors, journalists, educators**. Each person has a `profession`, an `affiliation`, `domains`, a `homepage`, a one-sentence `relevance` (the evidence they are in scope) and `external_ids` (OpenAlex, ORCID, Google Scholar, SSRN, Wikipedia). Skill [`people-discoverer`](../.agents/skills/people-discoverer/SKILL.md) finds and creates them *before* their content is crawled, links their channels, accounts, sites and papers, and queues them; `fsh kb person list --profession academic` filters. Skill [`person-profiler`](../.agents/skills/person-profiler/SKILL.md) then builds the profile: it finds and verifies the person's website, social accounts, newsletters, podcasts, courses, books, code and scholar pages, and stores each as a link with confidence and a line of evidence (`kb person link add|list`; unsure ones wait as `needs_review`). Design: [`specs/16`](../specs/16-people-first-discovery.md); scholar databases (Google Scholar, SSRN authors, RePEc, ORCID) are the next step.

## Matching

A text is linked to a person by itself only when **proof** stands in the data. Everything else waits in one review list, best hints first, and a "not the same person" stays.

| | |
|---|---|
| **Proof** | the same account on the same platform (its id, or its handle where there is no id); the same ORCID iD or company number (CIK); a page known to be the person's and the account that link to each other |
| **Hints** (points) | a page of the person links to the account 40; same OpenAlex author id 40; the account links to the person's page 20; equal full name 20, similar name 10; same employer 15; same co-author or show 10; same topics 5 |

- **Proof for exactly one person, and nothing against it:** linked. Two people with proof, another ORCID iD or CIK, an OpenAlex id that is somebody else's, or an earlier "not the same person" speak against it.
- **No proof and no hints:** somebody new. The same topics alone (5 points) count as no hint, because they are true of thousands.
- **The rest** is a question. The same name, the same employer and a link to the person's site (55 points) are still a question.
- **The same name is not the same person.** A new person with a taken id gets the next free one (`lee-oskarson-2`); the first record is not changed, and the answer names the other one (`same_name`).
- **The OpenAlex author id is a hint** because it was right for only 480 of 500 authors of real papers (96.0 %); a proof needs 98 %. The 40 points are a choice of this project.
- "Similar" is a short form (Ted, Theodore: a list in `fsh/core/evidence.py`), an initial, a missing middle name or another spelling. Accents, titles and the order of the words make no difference.

Readers store the people whom a source states as data (authors with their ids, the accounts of a thread). For all others, skill [`person-matcher`](../.agents/skills/person-matcher/SKILL.md) lets the agent read who speaks and hand it to `kb person match`. A card is stored with its speaker also while the question about the text waits.

### The review list

**You decide, no agent does yet.** On 2026-12-26 agents reviewed both sets of the [score](../evals/README.md): of the links after the review 94 of 99 and 151 of 162 were right, less than the 95 % that is wanted. Until FSH-23 (issue 20) repairs the review, agents leave every question open. The command does not stop them; their skills do.

```bash
fsh review list --type person                     # open questions, best hints first; --status owner|settled
fsh review decide 12 --as same --person jane-professor --reason "…"   # typed by you
```

The answers are `same`, `not-same` (one candidate less, the question stays), `new`, `no-person` (a company, a channel) and `owner` (an agent leaves it to you). Typed by you in a terminal a decision is stored as `by: owner` and needs a reason, no quote. An agent's is `by: agent` and needs a quote, too, copied word for word from the question or a stored text. An agent cannot decide what is settled or waits for you.

**"Not the same person" holds** for that account or id, else for that name in its source, on every way to a link, also when proof comes later. It stays when you or an agent then say who it is (`same`, `new`) or that it is nobody (`no-person`). Only you take it back, in a terminal: `fsh review decide 12 --as reopen --reason "…"` opens the question again without any of its answers, and `--as same` with that very person takes back the one about them.

`fsh persons review` works as before, on the same list. Links from before migration 011 that have only a name as evidence are not changed; they stand in the list.

An account, a website and the owner of a source prove other texts from then on. So `person alias add` (with a platform), `person link add`, `person appearance add` and a `person_id` in `source upsert` count at once only with proof, or with a reason and a quote, which is a decision; otherwise they wait in the list, too. Until FSH-23 agents give no quote there.

How well this works is measured: [`evals/README.md`](../evals/README.md).

```bash
fsh kb person list --ui
fsh kb person get tom-dante --ui          # profile, aliases, images, sources, appearances
fsh kb person cards tom-dante             # active cards he is cited in, by category
```

### Two records of one person

```bash
fsh person merge --from dup-id --into tom-dante   # everything of dup-id belongs to tom-dante
fsh person merges --person tom-dante              # the merges with their numbers
fsh person merge --undo 12                        # exactly the rows that merge 12 has moved go back
```

- **An agent merges only with [proof](#matching)** that the two are one person, by the same function that links a text. The same name, or the same name and employer, is none. Neither is what an agent has decided: an account or an id that a person has only through an agent's `same` or `new` does not speak for a merge, though it speaks against one. **Without proof only you merge**, in a terminal, where you type the id of the first record. What you have merged or taken back yourself, no agent changes.
- **"Not the same person" holds here, too:** as long as such a decision stands between the two, nobody merges them, you neither. Take it back first (`fsh review decide … --as reopen`).
- **Both have the same** (the same link, the same picture, a rulebook of the same name): the row of the first record stays with it and still counts for the person whom it leads to. The record of the second person is not changed, its main picture included.
- **Undo:** what came after the merge stays with the second person. A row that somebody has given to another person since stays there, a deleted one stays deleted, and what you or an agent changed in a row stays changed. A later merge of the second person into a third does not matter. A question that was decided while the two were one opens again. Undoing twice does nothing.
- A merge from before migration 012 was not written down and cannot be undone.
- Merges make no circle: a merged person is not merged again; name the person that they are now.

To remove a person or a text for good: [Forgetting](forget.md).

## Rulebooks

Skill [`person-skill-synthesizer`](../.agents/skills/person-skill-synthesizer/SKILL.md) rewrites a person's cards into seven sections (overview, setup and screening, entry and execution, trade management, risk and sizing, psychology and review, checklists) stored in `person_skills`. They live in the database, **not** in skill folders:

```bash
fsh strategy tom-dante                    # rendered markdown
fsh kb skill get tom-dante --render markdown
```

`/finsocnet:strategy <person>` and `/finsocnet:compare a,b <topic>` use them.

## Avatars and other images

Each person can have pictures stored **as files** (`data/media/persons/<id>/<hash>.<ext>`, content-addressed) with rows in `person_images`, and a primary avatar in `persons.avatar_path` (`avatar_sha256`, `avatar_mime`, `avatar_fetched_at`). Channel and profile icons of sources are kept too (`sources.avatar_*`).

```bash
# 1. a platform profile gives the picture URL; --ingest stores the source and downloads its icon
uv run .agents/skills/github-explorer/scripts/github.py profile <name> --ingest --run $R
# 2. link the source to the person (the agent does this when matching); without proof it waits for you
echo '{"person_id": "<person id>", "source_id": "<source id of the answer>", "role": "owner", "evidence": "…"}' > app.json
fsh kb person appearance add --file app.json --run $R
# 3. download every known avatar URL of the person (person field + linked sources); errors are listed per URL
fsh kb person avatar fetch --person kristjan-qullamaggie --run $R
# manual: a URL or a file the user gave you; --primary replaces the main picture; --kind banner|photo|logo
fsh kb person avatar add --person kristjan-qullamaggie --url https://example.org/me.png --platform web --run $R
fsh kb person avatar list --person kristjan-qullamaggie
```

Rules: only real images (checked by bytes, 200 B – 8 MB, png/jpeg/gif/webp); the first avatar becomes primary; only pictures the person publishes themselves; nothing is attached when the match between a handle and the person is uncertain (a company channel is not its founder). Profile pictures are returned by the profiles of Bluesky, GitHub, Stack Exchange, podcasts and RSS. The web UI shows them ([Web UI](web-ui.md)). Details: [`specs/12-person-images.md`](../specs/12-person-images.md).


## Static classification

People are classified into a fixed list of 16 classes in 7 groups (`fsh/core/classes.py`, `kb person classes`): trader, investor · portfolio manager, analyst, strategist · executive, founder · economist, central banker, regulator · academic, researcher · author, journalist, educator · **other** (the catch-all; a person that fits nothing is `other`, the list is not extended per person). The same applies to cards, content, sources, skills and vocabulary: see `kb taxonomy` and [Concepts](concepts.md). Content and sources are classified by **medium** (video, audio, article, social, paper, book, code, document, other), never by platform, so new platforms need no change.

`kb person coverage <id>` shows what we hold about a person (profile fields, links by kind, content by medium: listed / fetched / mined, cards) and the `gaps` an agent should fill.
