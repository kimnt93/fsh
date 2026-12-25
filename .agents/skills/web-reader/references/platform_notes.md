# Web Reader — platform notes

Implementation details for the adapter. Update this file (and add `kb lesson add --kind platform_change`) whenever an endpoint, selector or limit changes.

## Endpoints and methods

- `web.load_html(platform, url)`: one GET through `core.http`; the letters follow the header, else the `<meta charset>`
- `trafilatura.extract(html, output_format='markdown', include_comments=True, include_tables=True)`

## Verify in the Phase spike

- [ ] extraction quality on 10 trader blogs

## Change log

| Date | Change | Lesson |
|---|---|---|

## Phase 4 implementation notes (2026-10-28)

Since version 3 pages load over plain HTTP; no script of a page runs. trafilatura output falls back to DOM text under 200 characters.
