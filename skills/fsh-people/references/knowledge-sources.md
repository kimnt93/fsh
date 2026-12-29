# What somebody has published, and how to get all of it

The aim is every kind of text, not only the channel that the user named.

1. `fsh person coverage <id>`: `content_by_type` says what is listed, read and turned into cards, `gaps` what is missing.
2. For each gap the row below that fits.
3. Read with `--ingest --run R`, then `fsh agent cards <content id> --run R`.
4. Look at `coverage` again. Stop when `gaps` is empty, or each one left is closed (say where and which code) or was searched without a result (say with which words).
5. About 12 texts for a person in one round, more only while they still give cards.

| Kind | Find it | Read it with |
|---|---|---|
| articles, blog | `fsh read feed discover "<their site>"`, `fsh read page discover "<their site>"`, your own web search | `fsh read feed fetch`, `fsh read page fetch` |
| newspapers, magazines | your own web search for the name with "interview", "profile", "op-ed", in the language of their country; their own words before texts about them | `fsh read page fetch`; behind a payment: closed |
| books | `fsh read crossref search "<name>"`, `fsh read openlibrary fetch <ISBN>` | a file that the user gives you, or an open one of the author or publisher: `fsh read document fetch` |
| talks, lectures | pages of speakers at conferences, nobelprize.org, speeches of central banks | `fsh read document fetch` for slides and transcripts; a recording only when there is no text |
| podcasts | your own web search for their show and for shows they were a guest in, then `fsh read podcast list "<feed>"` | `fsh read podcast fetch`; the site of the show for a transcript |
| papers | `fsh read openalex profile "<name>"`, `fsh read arxiv search "<name>"`, their own list of papers | `fsh read openalex fetch … --pdf`, `fsh read document fetch` |
| lecture notes | the page of their university, open courses | `fsh read document fetch` |
| letters, reports, filings | the site of the fund or the company, of the agency | `fsh read document fetch`, `fsh read page fetch` |
| posts | `fsh read bluesky list <handle>`, `fsh read hackernews list <user>`; other networks only when the user has turned the site on | `fetch` of the same source, or `fsh agent read <site> "<what>"` |
| who is who | the number on their Wikipedia page ("Wikidata item") | `fsh read wikidata fetch Q<number> --ingest`: anybody can edit it, so check each account on a page of the person |

## What usually exists

| Profession | Look first for |
|---|---|
| trader, investor | their channel or newsletter, podcasts, books, forum posts, interviews |
| portfolio manager, strategist, analyst | letters of the fund, notes, talks, interviews, books |
| executive, founder | letters to shareholders, remarks on earnings calls, talks, books, the blog of the company |
| economist, central banker, regulator | speeches and testimony at the institution, working papers, press conferences, books |
| academic, researcher | papers, lecture notes, textbooks, prize lectures, op-eds |
| author, journalist | books, their page at the paper, newsletters |
| educator | open course pages, podcasts, books |

## How good is it

- Their own words before texts about them. A text about them is fine for who they are, and for cards only where it quotes them.
- The whole text, not the abstract or the first lines. What is cut off or behind a payment is noted as that, never pieced together.
- Different kinds, old and new, at least two places, at least one of their own. Forty cards from one channel are no complete picture.
