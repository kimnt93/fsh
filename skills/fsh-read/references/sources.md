# Which source reads which address

The first row that fits counts. `fsh read` alone names the sources, `fsh read <source> <word> --help` the options.

| Address or target | Source | Its page |
|---|---|---|
| `podcasts.apple.com/…`, a feed with recordings | `podcast` | [podcast](podcast.md) |
| a recording on this computer, or the address of an audio file | `document`, `podcast transcribe` | [recording](recording.md) |
| `stackoverflow.com/questions/…`, `<site>.stackexchange.com/questions/…` | `stackexchange` | [stackexchange](stackexchange.md) |
| a forum | `forum` | [forum](forum.md) |
| `arxiv.org/abs/…`, `arxiv.org/pdf/…` | `arxiv` | [arxiv](arxiv.md) |
| `doi.org/…`, `ssrn.com/…`, `nber.org/papers/…`, `openalex.org/…` | `openalex` | [papers and books](papers.md) |
| the record of a book, an ISBN; a number of Wikidata (`Q…`) | `openlibrary`, `crossref`; `wikidata` | [papers and books](papers.md) |
| `github.com/<owner>/<repository>` | `github` | [github](github.md) |
| `bsky.app/profile/…` | `bluesky` | [bluesky](bluesky.md) |
| `news.ycombinator.com/item?id=…` | `hackernews` | [hackernews](hackernews.md) |
| a file, or an address that ends in `.pdf`, `.epub`, `.docx` | `document` | [document](document.md) |
| a blog, a newsletter or a news site | `feed`, then `page` | [feed](feed.md) |
| any other open page | `page` | [page](page.md) |
| X, Reddit, YouTube, LinkedIn, Facebook, Substack | only `fsh agent read <site> "<what>"`, when `fsh site list` says `on` | |
| words without an address | `search` at the sources that fit, and your own web search | |

Every `fetch --ingest` stores a text once. The id says where it is from: `podcast:…`, `web:…`, `forum:…`, `arxiv:…`, `github:…`, `hn:…`, `bluesky:…`, `stackexchange:…`, `paper:…`, `book:…`, `file:…`. The same article from a feed and from its page is one text.
