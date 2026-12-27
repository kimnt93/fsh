# Paper & Code Explorer (arXiv) — platform notes

Implementation details for the adapter. Update this file (and add `kb lesson add --kind platform_change`) whenever an endpoint, selector or limit changes.

## Endpoints and methods

- `https://arxiv.org/abs/<number>`: `<meta name="citation_…">`, `.primary-subject`, `.submission-history`; the PDF is `/pdf/<number>`. The interface of arXiv at its own host is closed by its robots.txt
- Hugging Face papers API

## Verify in the Phase spike

- (nothing open)

## Change log

| Date | Change | Lesson |
|---|---|---|

## Phase 4 implementation notes (2026-10-28)

Verified live on 2026-10-28: Hugging Face `GET /api/papers/search?q=` and `/api/daily_papers` (the old `/api/papers?q=` no longer returns the same shape); `/api/papers/<id>` gives `githubRepo`. 

Since 2026-12-27 a paper is read from its page on arxiv.org; `tests/fixtures/paper/arxiv.html` is that page, cut down to its marks.
