# Dispatch rules: target → skill

Check rows top to bottom; the first match wins. Script paths are `.agents/skills/<skill>/scripts/<script>`.

Closed sites: fsh reads no X, Reddit, YouTube, LinkedIn, Facebook, Instagram, Threads, Discord, Telegram, Substack, TradingView, Seeking Alpha, TikTok, Medium, StockTwits or SEC EDGAR at the moment, and no result pages of search engines. Keep such a link as a fact about the person or the topic, set its queue item to `skipped` with the reason `closed site`, and look for no other way to it. The skill of a closed site only says so.

| Target pattern | Skill | Script · subcommand |
|---|---|---|
| `podcasts.apple.com/…`, RSS feed with `<enclosure>` audio | podcast-explorer | `podcast.py profile`, `list` / `fetch` |
| `stackoverflow.com/questions/<id>`, `<site>.stackexchange.com/questions/<id>` | stackexchange-explorer | `stackexchange.py fetch --site …` |
| host listed in `config/forums.yaml`, or a page with forum engine markers | forum-explorer | `forum.py fetch` / `list` |
| `arxiv.org/abs/…`, `arxiv.org/pdf/…` | paper-code-explorer | `papers.py fetch` |
| `ssrn.com/abstract=…`, `papers.ssrn.com/…`, `doi.org/…`, `openalex.org/…`, `nber.org/papers/…` | research-explorer | `research.py fetch` |
| `github.com/<o>/<r>` | github-explorer | `github.py fetch` / `tree` |
| `bsky.app/profile/<h>[/post/<id>]` | bluesky-explorer | `bluesky.py …` |
| `news.ycombinator.com/item?id=…` | hackernews-explorer | `hackernews.py fetch` |
| URL ending `.pdf`, `.epub`, `.docx`, or a local path | document-reader | `document.py fetch` |
| Vimeo or another open video URL | audio-transcriber + web-reader | `web.py fetch` for metadata, `transcribe.py` for speech |
| any other open URL | web-reader | `web.py discover`, then `fetch` |
| `target_kind = query` | the skills whose places fit (podcasts, papers, code, forums), and your own web search | `search` → enqueue results |
| `target_kind = person` | person-matcher + platform `profile` on every known alias; then your own web search for "<name> trader" to find other places | |
| `target_kind = book` | document-reader | only a file that the user gives you: `document.py fetch <path>` |
| `target_kind = paper` | paper-code-explorer or research-explorer | `search` / `fetch --pdf` |
