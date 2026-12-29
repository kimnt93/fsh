# Where to look for people of a field

Search in any language, more than once, and keep the names that come up again and again. `--new-only` hides what you have seen before; what you turn down gets `fsh seen mark --key <id> --status skipped --note "<why>" --run R`.

| Seed | Where to look |
|---|---|
| "leading traders / fund managers / chief executives of …" | your own web search for "best … hedge fund managers", "… interview series"; list pages of Wikipedia, rankings of funds, line-ups of conferences |
| professors, researchers | `fsh read openalex search "<topic>" --limit 25` (authors with several works), `fsh read openalex profile "<name>"`, staff pages of departments, author lists of SSRN and NBER |
| economists, central bankers, regulators | speaker pages of the institution (federalreserve.gov, ecb.europa.eu, bis.org), series of working papers |
| executives, founders | letters to shareholders, interviews, books |
| authors, journalists | book lists of publishers, column archives, guests of podcasts |
| traders, investors | blogs of trading firms and funds, podcasts with interviews (your own web search, then `fsh read podcast list "<feed>"`), authors who come up again in forums |
| people that fsh knows already | `fsh person list --no-sources`, `fsh person list --no-cards`, `fsh queue list` with `origin` `mention` |

## Write down for each, before you make a record

The name, the profession, one fact with the address of its page, `relevance` in one sentence, and one to three places. Who does not pass goes into the numbers of the run (`skipped`), not into the store.

For a **list** ("Nobel laureates", "100 central bankers"): take the list from a page that you have opened, and do one person after the other, each to the end. Never make all the records first to fill them later. How far you are says `fsh audit`, not your list.
