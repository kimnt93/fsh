# Research Explorer (SSRN, NBER, OpenAlex, Semantic Scholar) — platform notes

Implementation details for the adapter. Update this file (and add `kb lesson add --kind platform_change`) whenever an endpoint, selector or limit changes.

## Endpoints and methods

- `https://api.openalex.org/works?search=`
- `https://api.semanticscholar.org/graph/v1/paper/search?query=&fields=title,abstract,authors,year,openAccessPdf,externalIds`

- Books (`fsh/adapters/books.py`): `https://api.crossref.org/works?query.bibliographic=…&filter=type:book,type:monograph,type:edited-book,type:reference-book` (the same filter twice means OR) and `/works/<DOI>`; `https://openlibrary.org/isbn/<ISBN>.json` (leads to `/books/OL…M.json`), `/authors/OL…A.json`, `/works/OL…W.json`
- Closed by the robots.txt of openlibrary.org (2026-12-27): `/search`, `/api`. So a title is searched at Crossref alone.

## Verify in the Phase spike

- [ ] SSRN download behaviour

## Change log

| Date | Change | Lesson |
|---|---|---|

## Phase 4 implementation notes (2026-10-28)

Verified live on 2026-10-28: OpenAlex `/works?search=` (abstract comes as `abstract_inverted_index`). Semantic Scholar answered **429** without a key; use `--provider s2` sparingly. SSRN itself is not searched.
