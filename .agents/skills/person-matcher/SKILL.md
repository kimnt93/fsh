---
name: person-matcher
description: Resolve who is speaking or writing — match channel owners, podcast hosts and guests, authors, professors, executives, portfolio managers, commenters and handles across YouTube, X, Reddit, Discord, Substack, forums, books and papers to one canonical person, with aliases, appearances, confidence and a review list for the user. Use before mining content, when a new creator or guest appears, when the user asks "who is this trader", "is this the same person as …", "merge these people", or what waits in the review list.
license: MIT
compatibility: Requires the fsh repository (fsh kb CLI).
metadata:
  author: finsocnet
  version: "3.0.0"
  priority: "P1"
  status: ready
  phase: "2"
  spec: specs/03-pipelines.md
---

# Person Matcher

Knowledge belongs to people, not channels. One person can own a YouTube channel, guest on podcasts, post on X and write a book; all of it resolves to one `persons` row.
A text is linked to a person by itself only when proof stands in the data. Everything else waits in one review list.

**Until FSH-23 (issue 20) is merged, you do not review people on real data.** Measured on 2026-12-26, too many of the links that agents made in a review were wrong (94 of 99 and 151 of 162 right; the target is 95 %). So you leave every question open, and the user decides. This holds for `fsh review decide`, and for a reason with a quote in `kb person alias add`, `link add` and `appearance add`, which is the same decision.

## Procedure: identify the cast of a content item

1. The readers store the people that a source states as data (authors, the accounts of a thread) with `--ingest`, and link those with proof. `uv run fsh kb person match --content <content id> --run R` shows them and matches again.
2. Add whom the source does not state as data: read title ("ft.", "with", "interview"), description, byline and the first segments ("I'm …", "my guest today is …"). Write what the text says and nothing else, one mention each, and leave out what you do not know:
   ```json
   [{"content_id": "podcast:abc:1", "role": "guest", "name": "Ada Example", "affiliation": "Fabrikam Capital", "links": ["https://ada.example"]},
    {"content_id": "podcast:abc:1", "role": "host", "name": "Ben Example", "platform": "x", "handle": "benexample"}]
   ```
   `role`: `account`, `author`, `host`, `guest`, `filer`, `speaker`. More fields: `seq`, `account_id`, `registry` (`orcid`, `openalex`, `cik`: only an id that you saw on a page). `kb person match --file mentions.json --run R`.
3. The answer says for each mention: `linked` (with its proof), `review` (with the number of its question), `new` (no proof, no hints: nobody we know) or `no_person`.
4. `new` and they state knowledge in this content or own a source: make a record, with `--create` on the same call or with a richer `person.json` and `kb person upsert --file person.json --run R`:
   ```json
   {"id": "example-guest", "canonical_name": "Example Guest", "moniker": "ExampleG",
    "bio": "Prop trader since 2012; runs a small-cap desk.", "trading_style": "Small-cap momentum",
    "primary_markets": "US equities", "verified_records": null, "visibility": "public",
    "aliases": [{"alias": "@exampleg", "platform": "x"}, {"alias": "Example Guest", "platform": ""}]}
   ```
   `id` = lowercase ASCII slug of the canonical name. Anyone who publishes knowledge about markets or economics is a person, not only traders: set `profession` (`trader`, `portfolio_manager`, `investor`, `executive`, `founder`, `economist`, `academic`, `researcher`, `analyst`, `strategist`, `author`, `journalist`, `educator`, `regulator`, `central_banker`, `other`), `affiliation`, `domains` and `relevance` (one sentence of evidence that they are about markets/economics); use `trading_style` / `primary_markets` only for people who trade. `external_ids` holds ids you saw on a page (`orcid` and `cik` prove; `openalex` is a hint; `google_scholar`, `ssrn`, `wikipedia` are only kept); never guess one. To go looking for people (rather than identify those already in front of you) use `people-discoverer`. `visibility: "private_source"` when the person only appears in closed groups/servers.
5. Mining goes on while a question waits: a card is stored with its speaker, and the link of the text waits in the review list.

`source upsert` with a `person_id` names an owner only when proof or a decision is there; otherwise the answer has `owner.review`, and the question waits for the user.

**The same name is not the same person.** `person upsert` answers `created` with the id that was given out: when the id is taken it is the next free one (`lee-oskarson-2`), and `same_name` lists the others: look at them. `exists`: the data prove that it is a person we know; nothing was changed. `unchanged`: the same call was made before. To complete a record: the same command with `--update` and its id.

## The review list

You read it, tell the user how many questions wait, and show the best ones with what speaks for and against each candidate. **The user decides**, in a terminal of their own:

```bash
uv run fsh review list --type person                       # best hints first; --status owner|settled
uv run fsh review decide 12 --as same --person <id> --reason "<why>"      # typed by the user
```

Until FSH-23 the rest of this section only explains the command. Use it on no question about real data.

```bash
uv run fsh review decide 12 --as same --person <id> --reason "<why>" --quote "<words>" --run R
uv run fsh review decide 13 --as new --reason … --quote … --run R [--record person.json]
uv run fsh review decide --file answers.json --run R       # [{"id", "as", "person"?, "reason", "quote", "in"?}]
```

Read [references/review.md](references/review.md) first: what proof is, what hints are, and when to answer `same`, `not-same`, `new`, `no-person` or `owner`.

- The quote is copied word for word from the question or a stored text; `--in <content id>` names another stored text, such as the person's website (`web-reader … --ingest`).
- `not-same --person <id>` drops one candidate and keeps the question open for the others.
- **"Not the same person" holds**: for the account or id, else for the name in its source, on every way to a link, also when proof comes later. `CONFLICT` means that somebody has decided otherwise. Only the user takes a decision back, in a terminal (`--as reopen`); never imitate one.
- `owner` leaves it to the user (`fsh review list --status owner`). In a terminal, use `--by agent`.

## Accounts, links and appearances by hand

An account that is known to be a person's proves every text of it from then on. So an account, a link or an appearance without proof is stored as `needs_review` and waits in the review list for the user. Until FSH-23 leave `--quote` and `quote` out, and put the words you saw into the reason: with a reason **and** a quote the command takes it as your decision.

| What | Command |
|---|---|
| an account | `kb person alias add --person <id> --alias "<handle>" --platform <p> --reason "<why, with the words you saw>" --run R` |
| another name | `kb person alias add --person <id> --alias "<name>" --run R` |
| a website, a profile page | `kb person link add --file link.json --run R`: `evidence` is the reason, with the words you saw |
| an appearance | `kb person appearance add --file appearance.json --run R`: `role` (`owner`, `guest`, `host`, `co_host`, `author`, `co_author`, `commenter`, `member`, `archive`, `mentioned`), `evidence` |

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
| remove a person or a text for good | only the user, in a terminal: `fsh forget` (`docs/forget.md`). Never do it for them |
| uncertain matches | `fsh review list --type person` shows them; the user decides, there or with `fsh persons review` |

## Speaker attribution in interviews

Questions and introductions → host. Long first-person answers about their own trading → guest. Use names spoken ("thanks, Tim"), turn-taking, topic continuity. Confidence 0.6–0.9 for interviews, 0.95 for solo content. Details: `specs/03-pipelines.md` §6.
