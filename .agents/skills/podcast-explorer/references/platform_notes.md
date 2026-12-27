# Podcast Explorer — platform notes

Implementation details for the adapter. Update this file (and add `kb lesson add --kind platform_change`) whenever an endpoint, selector or limit changes.

## Endpoints and methods

- `https://itunes.apple.com/lookup?id=<id>` → `feedUrl`
- RSS `<podcast:transcript>` (VTT/SRT/JSON), `<podcast:person>` (role `host` when none is given; those of the episode in place of those of the show)

## Verify in the Phase spike

- (nothing open)

## Change log

| Date | Change | Lesson |
|---|---|---|
| 2026-12-27 | The search is gone: robots.txt of itunes.apple.com says `Disallow: /search*`; `/lookup?id=` is open | |

## Phase 4 implementation notes (2026-10-28)

Verified live on 2026-10-28: iTunes Search API and a real show feed (`feeds.megaphone.fm`). Podcasting 2.0 `<podcast:transcript>` handling (VTT, SRT, JSON) is covered by unit tests only; the sample feed has no transcript tags.
