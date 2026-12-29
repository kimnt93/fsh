# Where a person can be (check what fits their profession)

| Kind | Places | How to look |
|---|---|---|
| website | personal site, company/fund/university page, speaker bio, "about" page | channel About links; your own web search for the name and "official site"; `fsh read page fetch` |
| social | X, LinkedIn, Instagram, Facebook, TikTok, Threads, Bluesky, Mastodon, Reddit, Telegram, Discord, StockTwits, TradingView | the links on the person's own site; `fsh read bluesky profile <handle>`. The other networks are read only when the user has turned the site on. Store a link that the person's own site names, else note it as not possible |
| video / audio | YouTube channels (main, clips, second channel), podcasts, Spotify/Apple shows, interview series | your own web search, then `fsh read podcast profile "<feed or Apple page>"`; a channel only from the person's own site |
| newsletter | Substack, beehiiv, Medium, Ghost, Seeking Alpha author page, own domain | `fsh read feed discover "<site>"` on their own domain; the rest only as links |
| code | GitHub, GitLab, Pine scripts on TradingView | `fsh read github profile <user>` |
| paper / scholar | OpenAlex, Semantic Scholar, SSRN author page, NBER, RePEc, ORCID, Google Scholar | `fsh read openalex profile "<name>"`; `fsh read page fetch` for the other open pages; keep ids in `external_ids` |
| wiki | Wikipedia, Wikidata | `fsh read page fetch` of the article; it often lists official site and handles |
| course / book / store | course platforms, book pages (Amazon, publisher), shop | the official site or the publisher's page |

Executives and founders: company "leadership" page, shareholder letters, conference talks. Professors and researchers: department page, CV, working-paper series. Central bankers and regulators: institution page, speeches. Traders: prop firm or fund page, course site, interview appearances.
