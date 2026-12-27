# Where a person can be (check what fits their profession)

| Kind | Places | How to look |
|---|---|---|
| website | personal site, company/fund/university page, speaker bio, "about" page | channel About links; your own web search for the name and "official site"; `web.py fetch` |
| social | X, LinkedIn, Instagram, Facebook, TikTok, Threads, Bluesky, Mastodon, Reddit, Telegram, Discord, StockTwits, TradingView | the links on the person's own site; `bluesky.py profile <handle>`. The other networks are closed sites: store a link that the person's own site names, else list it as `not_possible` |
| video / audio | YouTube channels (main, clips, second channel), podcasts, Spotify/Apple shows, interview series | your own web search, then `podcast.py profile <feed or Apple page>`; a channel only from the person's own site |
| newsletter | Substack, beehiiv, Medium, Ghost, Seeking Alpha author page, own domain | `rss.py discover <site>` on their own domain; the rest only as links |
| code | GitHub, GitLab, Pine scripts on TradingView | `github.py profile <handle>` |
| paper / scholar | OpenAlex, Semantic Scholar, SSRN author page, NBER, RePEc, ORCID, Google Scholar | `research.py profile "<name>"`; `web.py fetch` for the other open pages; keep ids in `external_ids` |
| wiki | Wikipedia, Wikidata | `web.py fetch` of the article; it often lists official site and handles |
| course / book / store | course platforms, book pages (Amazon, publisher), shop | the official site or the publisher's page |

Executives and founders: company "leadership" page, shareholder letters, conference talks. Professors and researchers: department page, CV, working-paper series. Central bankers and regulators: institution page, speeches. Traders: prop firm or fund page, course site, interview appearances.
