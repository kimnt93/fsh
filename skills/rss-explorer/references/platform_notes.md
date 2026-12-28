# RSS Explorer — platform notes

Implementation details for the adapter. Update this file (and add `kb lesson add --kind platform_change`) whenever an endpoint, selector or limit changes.

## Endpoints and methods

- feedparser, on the bytes that `fsh/core/http.py` loaded: it never opens an address or a file itself
- `ETag` / `Last-Modified` go back to the same address for 7 days; 304 means nothing new

## Verify in the Phase spike

- (nothing open)

## Change log

| Date | Change | Lesson |
|---|---|---|

## Phase 4 implementation notes (2026-10-28)

Verified live on 2026-10-28: a real RSS feed (federalreserve.gov press releases). Entries with full `content:encoded` become records; others point to web-reader.
