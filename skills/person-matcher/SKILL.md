---
name: person-matcher
description: Resolve who is speaking or writing — match channel owners, podcast hosts and guests, authors, professors, executives, portfolio managers, commenters and handles across YouTube, X, Reddit, Discord, Substack, forums, books and papers to one canonical person, with aliases, appearances, confidence and a review list for the user. Use before mining content, when a new creator or guest appears, when the user asks "who is this trader", "is this the same person as …", "merge these people", or what waits in the review list.
license: MIT
compatibility: Requires the fsh repository (fsh kb CLI).
metadata:
  author: finsocnet
  version: "3.1.0"
  priority: "P1"
  status: ready
  phase: "2"
  spec: specs/03-pipelines.md
---

# Person Matcher

Knowledge belongs to people, not channels. One person can own a YouTube channel, guest on podcasts, post on X and write a book; all of it resolves to one `persons` row.
A text is linked to a person by itself only when proof stands in the data. Everything else waits in one review list.

**You answer the questions first, and the user decides.** Only your `new` takes effect by itself, and only when nobody we know is tied to the account and nobody has answered before. Every other answer of yours is a proposal: it links nothing, and the question waits for the user. Never run `fsh persons review`, and never imitate a terminal for it: there the user answers before they see what you said.

## Procedure: identify the cast of a content item

1. The readers store the people that a source states as data (authors, the accounts of a thread) with `--ingest`, and link those with proof. `uv run fsh kb person match --content <content id> --run R` shows them and matches again.
2. Add whom the source does not state as data: read title ("ft.", "with", "interview"), description, byline and the first segments ("I'm …", "my guest today is …"). Write what the text says and nothing else, one mention each, and leave out what you do not know:
   ```json
   [{"content_id": "podcast:abc:1", "role": "guest", "name": "Ada Example", "affiliation": "Fabrikam Capital", "links": ["https://ada.example"]},
    {"content_id": "podcast:abc:1", "role": "host", "name": "Ben Example", "platform": "x", "handle": "benexample"}]
   ```
   `role`: `account`, `author`, `host`, `guest`, `filer`, `speaker`. More fields: `seq`, `account_id`, `registry` (`orcid`, `openalex`, `cik`: only an id that you saw on a page). `kb person match --file mentions.json --run R`.
3. The answer says for each mention: `linked` (with its proof), `review` (with the number of its question), `new` (no proof, no hints: nobody we know) or `no_person`.
4. `new` (nobody we know is tied to them) and they state knowledge in this content or own a source: make a record, with `--create` on the same call or with a richer `person.json` and `kb person upsert --file person.json --run R`:
   ```json
   {"id": "example-guest", "canonical_name": "Example Guest", "moniker": "ExampleG",
    "bio": "Prop trader since 2012; runs a small-cap desk.", "trading_style": "Small-cap momentum",
    "primary_markets": "US equities", "verified_records": null, "visibility": "public",
    "aliases": [{"alias": "@exampleg", "platform": "x"}, {"alias": "Example Guest", "platform": ""}]}
   ```
   `id` = lowercase ASCII slug of the canonical name. Anyone who publishes knowledge about markets or economics is a person, not only traders: set `profession` (`trader`, `portfolio_manager`, `investor`, `executive`, `founder`, `economist`, `academic`, `researcher`, `analyst`, `strategist`, `author`, `journalist`, `educator`, `regulator`, `central_banker`, `other`), `affiliation`, `domains` and `relevance` (one sentence of evidence that they are about markets/economics); use `trading_style` / `primary_markets` only for people who trade. `external_ids` holds ids you saw on a page (`orcid` and `cik` prove; `openalex` is a hint; `google_scholar`, `ssrn`, `wikipedia` are only kept); never guess one. To go looking for people (rather than identify those already in front of you) use `people-discoverer`. `visibility: "private_source"` when the person only appears in closed groups/servers.
5. Mining goes on while a question waits: a card is stored with its speaker, and the link of the text waits in the review list. Answer the open questions in batches (below), not one by one while you mine.

`source upsert` with a `person_id` names an owner only when proof or a decision is there; otherwise the answer has `owner.review`, and the question waits for the user.

**The same name is not the same person.** `person upsert` answers `created` with the id that was given out: when the id is taken it is the next free one (`lee-oskarson-2`), and `same_name` lists the others: look at them. `exists`: the data prove that it is a person we know; nothing was changed. `unchanged`: the same call was made before. `CONFLICT`: an account, a page or an id of the record is tied to a person we know, and only the user makes a second record; nothing was stored. The same person: complete the known record. Perhaps somebody else: hand in the text with `person match` and leave the question to the user (`--as owner`). To complete a record: the same command with `--update` and its id.

## The review list

Answer the open questions in batches of 20 to 40. Read [references/review.md](references/review.md) first and judge by that page alone: which words settle a question, and when `owner` is the right answer. Judge each question yourself; no script decides.

```bash
uv run fsh review list --type person --limit 40                # what waits for you, best hints first
uv run fsh review decide --file answers.json --run R           # [{"id", "as", "person"?, "ground", "reason", "quote", "in"?}]
uv run fsh review decide 13 --as new --ground name --reason "<why>" --quote "<words>" --run R [--record person.json]
uv run fsh review list --type person --status owner            # what waits for the user, with your proposal
```

Then tell the user how many questions wait for them and that `fsh persons review`, typed in their own terminal, asks them one by one. Do not tell them what you have proposed unless they ask: they answer first.

| Your answer | What it does |
|---|---|
| `new`, nobody tied, no earlier answer | takes effect: an own record |
| `new` else, `same`, `no-person` | a proposal; the question waits for the user |
| `not-same` | only about one appearance or one link: a proposal; about a mention refused |
| `owner` | the question waits for the user, without a proposal. A right answer, not a failure |

- The quote is copied word for word from the question or a stored text; `--in <content id>` names another stored text, such as the person's website (`web-reader … --ingest`).
- The same answer again changes nothing; another one about a question that waits for the user is a `CONFLICT`.
- **The user's "not the same person" holds**: for the account or id, else for the name in its source, on every way to a link, also when proof comes later. `CONFLICT` means that somebody has decided otherwise. Only the user takes a decision back, in a terminal (`--as reopen`); never imitate one.
- If you work in a terminal, add `--by agent`: without it the answer is stored as the user's.

## Accounts, links and appearances by hand

An account that is known to be a person's proves every text of it from then on. So an account, a link or an appearance without proof is stored as `needs_review` and waits in the review list. With a reason, a quote and a `ground` of `same` (`page`, `link`, `detail`, `id`) it is stored as your proposal, and the question goes to the user. When one of the three is missing it stays an open question.

| What | Command |
|---|---|
| an account | `kb person alias add --person <id> --alias "<handle>" --platform <p> --reason "<why>" [--quote "<words>" --in <content id> --ground <word>] --run R` |
| another name | `kb person alias add --person <id> --alias "<name>" --run R` |
| a website, a profile page | `kb person link add --file link.json --run R`: `evidence` is the reason; `quote`, `quote_in` and `ground` make it a proposal |
| an appearance | `kb person appearance add --file appearance.json --run R`: `role` (`owner`, `guest`, `host`, `co_host`, `author`, `co_author`, `commenter`, `member`, `archive`, `mentioned`), `evidence`; `quote`, `quote_in` and `ground` as with a link |

`kb person candidates --name … [--handle … --platform …] [--content …]` searches: score 1.0 is proof, any other is the points of the hints / 100. An equal name alone is 0.2.

## Pictures (avatar and other images)

Every confirmed or newly created person gets a picture when one can be found (`persons.avatar_path`, table `person_images`, files in `data/media/persons/<id>/`):

1. For each platform handle of the person, run that platform's `profile <handle> --ingest --run R`. The profile's `avatar_url` is stored on the source (and the icon downloaded to `data/media/sources/`).
2. Link the source to the person: `kb person appearance add` with `role: owner` and `evidence` (above). With proof it also sets the owner of the source; else that waits for the user.
3. `kb person avatar fetch --person <id> --run R` downloads every known avatar URL (the person's own `avatar_url` and those of linked sources); failures are listed per URL, not fatal. The first avatar becomes the primary one.
4. Nothing found: look at the person's own website or the official page of a channel (`web-reader`, `og:image`) and use `kb person avatar add --person <id> --url <image url> --platform web --run R` (or `--file` for a file the user gave you). Add `--primary` to replace the main picture, `--kind banner|photo|logo` for other images.
5. Use only pictures the person publishes themselves (profile pictures, official site images). Do not scrape search-engine image results or private photos. A wrong face is worse than none: when the match between handle and person is uncertain, do not attach an image.

`kb person avatar list --person <id>` shows what is stored; only real images are accepted (checked by bytes), at most 8 MB.

## Other tasks

| Task | Command |
|---|---|
| list people | `kb person list` (with card/appearance counts) |
| one person | `kb person get <id>` |
| fix a wrong speaker on a citation | `kb citation attribute <citation_id> --person <id> --role <role> --confidence <c> --run R` |
| merge duplicates | `kb person merge --from <dup> --into <keep> --run R`: only with proof (the same account, ORCID iD or CIK). `CONFLICT`: tell the user, who can merge them in a terminal |
| take a merge back | `kb person merges --person <id>`, then `kb person merge --undo <number> --run R`; a merge of the user only the user takes back |
| a link, an account or an appearance is not theirs | `fsh person link add` or `fsh person appearance add` with `match_status: "rejected"`, evidence, quote and ground: it waits for the user. `… remove` answers `CONFLICT`: only the user takes a tie away, in a terminal |
| a record that you made by mistake | `kb person remove <id> --reason … --run R` while it has nothing but names; else merge with proof, or tell the user, who can remove it |
| remove a person or a text for good | only the user, in a terminal: `fsh forget` (`docs/forget.md`). Never do it for them |
| uncertain matches | `fsh review list --type person` shows them: answer them as above; the user decides with `fsh persons review` |

## Speaker attribution in interviews

Questions and introductions → host. Long first-person answers about their own trading → guest. Use names spoken ("thanks, Tim"), turn-taking, topic continuity. Confidence 0.6–0.9 for interviews, 0.95 for solo content. Details: `specs/03-pipelines.md` §6.
