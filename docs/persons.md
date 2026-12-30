# People and pictures

Knowledge belongs to **people**, not channels. A person has one canonical record; handles on many platforms are aliases; every citation says who said it and in which role.

## Who counts, and discovering them first

A person is anyone who publishes knowledge about markets or economics: **traders, portfolio managers, investors, CEOs and founders, economists, central bankers and regulators, professors and researchers, analysts, strategists, authors, journalists, educators**. Each person has a `profession`, an `affiliation`, `domains`, a `homepage`, a one-sentence `relevance` (the evidence they are in scope) and `external_ids` (OpenAlex, ORCID, Google Scholar, SSRN, Wikipedia). Skill [`fsh-people`](../skills/fsh-people/SKILL.md) finds and creates them *before* their content is crawled, links their channels, accounts, sites and papers, and queues them; `fsh kb person list --profession academic` filters. It then builds the profile: it finds and verifies the person's website, social accounts, newsletters, podcasts, courses, books, code and scholar pages, and stores each as a link with confidence and a line of evidence (`kb person link add|list`; unsure ones wait as `needs_review`). Design: [`specs/16`](../specs/16-people-first-discovery.md); scholar databases (Google Scholar, SSRN authors, RePEc, ORCID) are the next step.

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
- **Somebody whom the data tie to a person we know gets no second record from an agent**: see [below](#no-second-record-for-somebody-we-know).
- **The OpenAlex author id is a hint** because it was right for only 480 of 500 authors of real papers (96.0 %); a proof needs 98 %. The 40 points are a choice of this project.
- "Similar" is a short form (Ted, Theodore: a list in `fsh/core/evidence.py`), an initial, a missing middle name or another spelling. Accents, titles and the order of the words make no difference.

Readers store the people whom a source states as data (authors with their ids, the accounts of a thread). When an agent has started the reader, the links between a page and an account count only from the next session on, because an agent does not see them (`fsh agent cards` looks again before it reads the text). Whom only a title names, an agent hands in with `fsh person match` (skill [`fsh-people`](../skills/fsh-people/SKILL.md)). A card is stored with its speaker also while the question about the text waits.

### The review list

**An agent answers first, and you decide.** The questions show words of the texts, so the agent is one in a [locked session](sessions.md#an-agent-reads-for-you): `fsh agent people` answers up to 15 of them, and `fsh agent run` takes some in turn. To every other agent `fsh review list --type person` says only how many wait. On its own an agent settles only one thing: that somebody is **new**. That takes effect at once when nobody we know is tied to them (by proof, by a page that links to or from the account, or by the same OpenAlex author id) and nobody has answered the question before. Such a person gets a record of their own. Every other answer of an agent is a **proposal**: it changes no link, no account and no record, and the question waits for you.

Why: agents reviewed the sets of the [score](../evals/README.md) on 2026-12-26, and too many of their links were wrong. A wrong link puts the words of one person into the mouth of another. A question that waits harms nothing: the card is stored, and its speaker is marked as not confirmed.

```bash
fsh persons review                            # you, in a terminal: question after question
fsh persons review --answers '…'              # what you have answered on the page of fsh dashboard, up to 20 at once
fsh review list --type person                 # you, in a terminal: what still waits for an agent; --status owner: for you; settled
fsh agent people                              # a session answers up to 15 questions
fsh review decide 12 --as same --person jane-professor --reason "…"   # one question, typed by you
```

**`fsh persons review`** wants the word `people` typed first, then for each question one key and Enter:

| Key | Meaning |
|---|---|
| a number | this person |
| `n` | somebody new |
| `f` | a firm or a channel, no person |
| `x` | not this person (only for a question about one appearance or one link) |
| `m` | another person we know |
| `s` | leave it open; it comes last the next time |
| `q` | stop |

- It asks what an agent has already looked at, those with the most cards first, and says how many questions still wait for an agent.
- **You do not see what an agent has proposed before you have answered.** The terminal does not say whether it has, either; the [page Review](dashboard.md#answering-in-review) says that it has, not what. If the two answers differ, it shows the agent's: Enter keeps yours, another key changes it.
- At the end it says how many you have answered and left, the median of the seconds, and your minutes of the last 7 days.
- **The same questions stand on the page Review of [`fsh dashboard`](dashboard.md#answering-in-review).** There you press your answers, and the page writes the command `fsh persons review --answers '…'`. The terminal says them in words, wants `people` typed, and stores them in one step. A question that has changed since you saw it is left out, with the reason.
- Without a terminal it only lists the questions. `--confirm`, `--reject` and `--reassign` want the terminal and the typed word, too.

A record that comes with `new` is refused like one of `person upsert`: with `CONFLICT` when the data tie it to a known person, and with `GONE` when it names somebody whom you have [forgotten](forget.md).

**The answers** are `same`, `not-same` (not this person; for an agent only about one appearance or one link), `new`, `no-person` (a firm, a channel) and `owner` (left to you). What you type is stored as `by: owner`, also when an agent said the same, and needs no quote. An agent's answer needs a reason, a quote that stands word for word in the question or a stored text, and a **ground**: the word for what settles it, from the [page for reviewers](../skills/fsh-people/session/review.md). An agent cannot decide what is settled or waits for you.

**Your "not the same person" holds** for that account or id, else for that name in its source, on every way to a link, also when proof comes later. A question keeps the name that it was asked with, whatever later texts call the same account. A text that gives only the new name is a question of its own. It stays when you then say who it is (`same`, `new`) or that it is nobody (`no-person`). Only you take it back, in a terminal: `fsh review decide 12 --as same` with that very person takes back the one about them, and `--as reopen --reason "…"` opens the question again without any of its answers. Its texts are open again, too, and an account that only this decision gave the person is taken away. That holds also when, since your answer, the account got another handle, the name in a text changed, a text got a source, or you had another text forgotten. What has proof links itself again, and what another answer of yours has linked stays. The same goes for a text that was linked by proof: when you say that it means somebody else or nobody, what the person has only because of that text goes with it, such as an account that it states, the page of that account and other texts with it.

**Once a week** up to 5 people whom an agent has called new and settled alone come back to your list, drawn by chance ([Are the cards right?](improving.md#the-sample)). When too many of them were somebody we know, agents only propose, until you activate a version of `fsh-people`.

**How often agents are right** stands in `fsh audit` under `people_review`, for each model and each answer: how many of their answers you have judged in `fsh persons review`, and how many were wrong. `shows_more_than_95_percent` says whether that is enough to show more than 95 %. It is read at 59 judged answers (at most 0 wrong) and at 181 (at most 4 wrong) and at no other number, because a count that is looked at after every answer gives luck too many chances.

Links from before migration 011 that have only a name as evidence are not changed; they stand in the list. What agents decided before migration 017 stays as it is.

An account, a website and the owner of a source prove other texts from then on. So `person alias add` (with a platform), `person link add`, `person appearance add` and a `person_id` in `source upsert` count at once only with proof. Everything else waits in the list. With a reason, a quote and a ground it waits as the agent's proposal, else as an open question.

### No second record for somebody we know

An agent stores a person with `fsh person upsert`. When the data [tie](#the-review-list) an account, a page or an id of the record to a person we know, the command answers `CONFLICT`, names that person and stores nothing, no other person of the same file either. A record counts with everything it says: each account, the homepage, the ids, however they are written (`@Name`, `https://x.com/name/`).

- **It is the same person:** the agent completes the known record (`--update` with its id).
- **Perhaps it is somebody else:** the agent hands in what the text says as a mention (`fsh person match`) and leaves the question to you (`fsh review decide <number> --as owner`).
- **You make the record** when you type the same command in a terminal: it shows whom the data tie them to, and you type the id of the new person. You are asked only when there is a tie. No option, setting or pipe makes an agent the owner.
- **What stays:** with proof the answer is `exists`, the same call again is `unchanged`, a namesake without a tie gets an own record, and whoever you have said is not this person ("not the same person") is free again.
- **The other ways are closed, too:** `--create`, `new` with a `--record` that names more than the question does, and `--update` that would write the homepage or the OpenAlex id of somebody else into a bare record.

### Taking an account, a link or a person away

**Only you take away what ties a person to an account, a page or a text**, in a terminal, where you type the id of the person (for an appearance its number). Else an agent could remove the tie first and then say that the account belongs to somebody new.

```bash
fsh person link remove --person tom-dante --url https://example.net/tom
fsh person alias remove --person tom-dante --platform x --alias @tom     # an account
fsh person appearance remove 12
fsh person remove tom-dante-2 --reason "made by mistake"
```

- **An agent gets `CONFLICT`**, and the hint names what it can do: say with a reason, a quote and a ground that the link or the appearance is not theirs. That waits for you in the review list. No option, setting or pipe makes an agent the owner.
- **What you remove does not come back by itself:** the answer that gave the person this account is taken back, too, and the texts that hung on it alone are open again. Only [proof](#matching) links them again. A record of a person stays, also when it has nothing left.
- **An agent still removes** a plain name, and a person who has nothing but names: no link, account, appearance, text, source, answer or id. A record that it made by mistake and that has one of these it merges with proof, or it asks you.
- **Nor does an agent overwrite a tie.** A link that counts keeps its account and its reason, a text keeps the account that it named first, and an OpenAlex author id stays (`not_changed` in the answer of `person upsert --update`; one more can stand beside it as `openalex_id`). The accounts to which a page of the person has ever linked still count when it is asked whether somebody is new.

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

- **An agent merges only with [proof](#matching)** that the two are one person, by the same function that links a text. The same name, or the same name and employer, is none. Neither is what an agent has decided: an account or an id that a person has only through an agent's answer does not speak for a merge, though it speaks against one. **Without proof only you merge**, in a terminal, where you type the id of the first record. What you have merged or taken back yourself, no agent changes.
- **Your "not the same person" holds here, too:** as long as it stands between the two, nobody merges them, you neither. Take it back first (`fsh review decide … --as reopen`). One that only an agent has given forbids no merge.
- **Both have the same** (the same link, the same picture, a rulebook of the same name): the row of the first record stays with it and still counts for the person whom it leads to. The record of the second person is not changed, its main picture included.
- **Undo:** what came after the merge stays with the second person. A row that somebody has given to another person since stays there, a deleted one stays deleted, and what you or an agent changed in a row stays changed. A later merge of the second person into a third does not matter. A question that was decided while the two were one opens again. Undoing twice does nothing.
- A merge from before migration 012 was not written down and cannot be undone.
- Merges make no circle: a merged person is not merged again; name the person that they are now.

To remove a person or a text for good: [Forgetting](forget.md).

## Rulebooks

Skill [`fsh-answer`](../skills/fsh-answer/SKILL.md) rewrites a person's cards into seven sections (overview, setup and screening, entry and execution, trade management, risk and sizing, psychology and review, checklists) stored in `person_skills`. They live in the database, **not** in skill folders:

```bash
fsh strategy tom-dante                    # rendered markdown
fsh kb skill get tom-dante --render markdown
```

`/finsocnet:strategy <person>` and `/finsocnet:compare a,b <topic>` use them.

## Avatars and other images

Each person can have pictures stored **as files** (`data/media/persons/<id>/<hash>.<ext>`, content-addressed) with rows in `person_images`, and a primary avatar in `persons.avatar_path` (`avatar_sha256`, `avatar_mime`, `avatar_fetched_at`). Channel and profile icons of sources are kept too (`sources.avatar_*`).

```bash
# 1. a platform profile gives the picture URL; --ingest stores the source and downloads its icon
fsh read github profile <name> --ingest --run $R
# 2. link the source to the person (the agent does this when matching); without proof it waits for you
echo '{"person_id": "<person id>", "source_id": "<source id of the answer>", "role": "owner", "evidence": "…"}' > app.json
fsh kb person appearance add --file app.json --run $R
# 3. download every known avatar URL of the person (person field + linked sources); errors are listed per URL
fsh kb person avatar fetch --person kristjan-qullamaggie --run $R
# manual: a URL or a file the user gave you; --primary replaces the main picture; --kind banner|photo|logo
fsh kb person avatar add --person kristjan-qullamaggie --url https://example.org/me.png --platform web --run $R
fsh kb person avatar list --person kristjan-qullamaggie
```

Rules: only real images (checked by bytes, 200 B – 8 MB, png/jpeg/gif/webp); the first avatar becomes primary; only pictures the person publishes themselves; nothing is attached when the match between a handle and the person is uncertain (a company channel is not its founder). Profile pictures are returned by the profiles of Bluesky, GitHub, Stack Exchange, podcasts and RSS. Details: [`specs/12-person-images.md`](../specs/12-person-images.md).


## Static classification

People are classified into a fixed list of 16 classes in 7 groups (`fsh/core/classes.py`, `kb person classes`): trader, investor · portfolio manager, analyst, strategist · executive, founder · economist, central banker, regulator · academic, researcher · author, journalist, educator · **other** (the catch-all; a person that fits nothing is `other`, the list is not extended per person). The same applies to cards, content, sources, skills and vocabulary: see `kb taxonomy` and [Concepts](concepts.md). Content and sources are classified by **medium** (video, audio, article, social, paper, book, code, document, other), never by platform, so new platforms need no change.

`kb person coverage <id>` shows what we hold about a person (profile fields, links by kind, content by medium: listed / fetched / mined, cards) and the `gaps` an agent should fill.
