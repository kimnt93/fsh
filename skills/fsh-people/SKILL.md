---
name: fsh-people
description: Find the people who publish about markets and economics, such as traders, fund managers, executives, economists, scholars and authors, and keep one record for each, with accounts, links, employer and picture, each with evidence. Settles whom a text means, starts the locked session that answers such questions, and explores everything somebody has published from one address. Use for "who is …", "find everything about …", "is this account really them", "leading people on …", "merge these two".
license: MIT
---

# fsh-people

Knowledge belongs to people, not to channels. One person can own a channel, be a guest in a podcast and write a book, and all of it leads to one record. People first, texts second: a source is read because of who stands behind it. In a checkout every command begins with `uv run fsh`. What holds everywhere stands in the skill `fsh`.

**The same name is not the same person.** A text is linked to somebody by itself only when a proof stands in the data: the same account, a link in both directions, the same ORCID iD or CIK. Everything else waits in one review list, and there the user decides.

## Who belongs here

Whoever publishes about markets, investing, trading, corporate finance or economics, whatever their job. Two things are needed, or no record is made:

- one sentence of evidence (`relevance`): a book, a paper, a talk, a letter, a series of posts or a role that is about markets or economics. Fame is not enough;
- one fact that can be checked: an employer, a role, a publication, a channel.

A single mention makes no record; it goes into the queue. `profession` is one of the words of `fsh person classes`: `trader`, `investor`, `portfolio_manager`, `strategist`, `analyst`, `executive`, `founder`, `economist`, `central_banker`, `regulator`, `academic`, `researcher`, `author`, `journalist`, `educator`, `other`.

## One person, from a name or an address

Do one person after the other, each to the end. Twenty done well are better than a hundred empty records.

1. `fsh run start --skill fsh-people --goal "<who>" --harness <your program> --model <your model>` gives `R`.
2. **Do we know them?** `fsh person candidates --name "<name>" --handle "<account>" --platform <p>`. A score of 1.0 is a proof: complete that record. Less is a hint, and an equal name alone (0.2) is none.
3. **Look at their own page first.** You read open pages with your own web tools; `fsh read page discover "<address>"` names where a page leads to. The address that the user gave you is a pointer, no proof: a fan page or an impostor is possible.
4. **Make or complete the record:** `fsh person upsert --file person.json --run R`, with `--update` for one that is there.
   ```json
   {"id": "jane-professor", "canonical_name": "Jane Professor", "moniker": "JaneProf", "profession": "academic",
    "affiliation": "Example University, Department of Finance", "domains": "asset pricing, market microstructure",
    "relevance": "Teaches asset pricing and published 'Liquidity and returns' (2019).", "homepage": "https://example.edu/~jane",
    "bio": "Two sentences in your own words.", "external_ids": {"openalex": "A5012345678", "orcid": "0000-0002-1825-0097"},
    "aliases": [{"alias": "@janeprof", "platform": "bluesky"}, {"alias": "Jane Professor", "platform": ""}]}
   ```
   The answer: `created`, also with the next free id when this one is taken (look at `same_name`); `exists`, the data prove that it is somebody we know; `CONFLICT`, an account, a page or an id belongs to somebody we know, and only the user makes a second record.
5. **Find their places,** with what fits their profession: [places](references/places.md). Is it really them? [Signals](references/matching.md).
6. **Store each place with its evidence:** `fsh person link add --person <id> --file links.json --run R`, each `{"url", "kind", "platform", "handle", "label", "confidence", "evidence"}`; `evidence` is one sentence that says what you saw and where. A source that publishes: `fsh read <source> profile "<address>" --ingest --run R`, then `fsh person appearance add --file app.json --run R` with `{"person_id", "source_id", "role": "owner", "evidence"}`. With a proof it is confirmed, else it waits for the user.
7. **Picture:** `fsh person avatar fetch --person <id> --run R` takes the pictures of the sources that are linked. Else `fsh person avatar add --person <id> --url "<picture on their own page>" --run R`. No picture is better than a wrong face.
8. **Everything they have published:** `list … --catalog` for each place (`fsh-read`), then by [kind of text](references/knowledge-sources.md): articles, interviews, books, talks, podcasts, papers, letters. `fsh person coverage <id>` names what is missing. Read first what they are known for, and put the rest into the queue with `--origin person_crosslink --origin-ref person:<id>`.
9. Cards: `fsh-cards`. With five or more, a rulebook: `fsh-answer`.
10. **Report** with the numbers of `fsh person coverage <id>` and `fsh audit`: which places are confirmed and which wait, what was listed, read and turned into cards, what is closed and why, what is in the queue. `fsh run end --run R --outcome success|partial --stats '{…}'`.

Other people whom they name go into the queue with `--origin mention`. To look for people of a field: [where to look](references/discovery.md).

**A record is complete** when `canonical_name`, `moniker`, `bio`, `profession`, `affiliation`, `domains`, `homepage`, `relevance` and a picture all come from pages you have opened. What you do not know stays empty and is named in the report. Never guess an address, an account or a number, and never write a life from memory.

## Whom a text means

1. The readers enter the people whom a source names as data, with `--ingest`, and link those with a proof. `fsh person match --content <content id> --run R` does it again.
2. People whom only the title names: `fsh person match --file mentions.json --run R`, each `{"content_id", "role", "name", "platform", "handle"}` with what stands there and nothing else. `role`: `account`, `author`, `host`, `guest`, `filer`, `speaker`.
3. The answer for each: `linked`, `review`, `new` (nobody we know) or `no_person`. For `new` you may make a record, with `--create` or with `upsert`.
4. The open questions need the words of the texts, so a locked session answers them: `fsh agent people --run R`, up to 15 at a time, or in turn in `fsh agent run --for 30m`. Only its answer "somebody new, and nobody is tied to them" takes effect. Every other one is a proposal.
5. **Then the user decides.** Say how many questions wait and that they type `fsh persons review` in their own terminal, or answer on the page Review of `fsh dashboard`. Do not say what was proposed: they answer first. Never do it for them.

A card is stored with its speaker while the question waits.

## Put a record right

| What | Command (each with `--run R`) |
|---|---|
| another name of theirs | `fsh person alias add --person <id> --alias "<name>"` |
| an account | the same with `--platform <p> --reason "<why>"`; without a proof it waits |
| two records of one person | `fsh person merge --from <id> --into <id>`: only with a proof. `CONFLICT`: the user can do it |
| your merge was wrong | `fsh person merges --person <id>`, then `fsh person merge --undo <number>` |
| a link or an account is not theirs | `fsh person link add` with `"match_status": "rejected"` and the reason: a proposal for the user |
| a record made by mistake | `fsh person remove <id> --reason "<why>"`, while nothing is tied to it |
| the wrong speaker on a card | `fsh citation attribute <citation id> --person <id> --role <role> --confidence 0.9` |

An answer of the user holds, also when a proof comes later, and only they take it back.

## Never

- Only what somebody publishes themselves, or what is public about their work. No home address, telephone number, family or private account.
- No login, and no way round a closed site. A link to one that the person's own page names is stored; the site itself is `not possible` in the report.
- `visibility: "private_source"` for somebody who appears only in closed groups.
