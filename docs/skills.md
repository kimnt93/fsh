# Skills and platforms

Every capability is a skill in [`.agents/skills/`](../.agents/skills/) (the open [Agent Skills](https://agentskills.io) format). Platform skills share one contract (`search`, `profile`, `list`, `fetch`, `--ingest`, `--enqueue`, `--save-cursor`, `--new-only`; see [Exploring](exploring.md)); their code is in `fsh/adapters/`. This page was generated from the skills' own descriptions on 2026-10-28; the SKILL.md of a skill is always the source of truth.

## Knowledge core

| Skill | What it does |
|---|---|
| [`knowledge-db`](../.agents/skills/knowledge-db/SKILL.md) | The fsh database CLI (`fsh kb`) over the single SQLite file data/knowledge.db |
| [`knowledge-transformer`](../.agents/skills/knowledge-transformer/SKILL.md) | Rewrite financial and trading knowledge from any text (video transcripts, podcasts, posts, comments, chat messages, articles, books, papers, filings, Pine Script or code) into canonical Know |
| [`knowledge-dedup`](../.agents/skills/knowledge-dedup/SKILL.md) | Decide whether a new Knowledge Card is the same as, refines, relates to, or contradicts existing cards, and commit the decision atomically so the knowledge base keeps exactly one card per id |
| [`knowledge-search`](../.agents/skills/knowledge-search/SKILL.md) | Answer trading and finance questions from the fsh knowledge base with cited Knowledge Cards |
| [`market-idea-miner`](../.agents/skills/market-idea-miner/SKILL.md) | Mine one stored content item (video, podcast episode, thread, chat window, article, book, paper, filing, code) end to end |
| [`translator`](../.agents/skills/translator/SKILL.md) | Detect the language of stored content and of user questions, and translate everything that is not English into English so it can be embedded and searched. Use whenever a content has no langu |

## People

| Skill | What it does |
|---|---|
| [`people-discoverer`](../.agents/skills/people-discoverer/SKILL.md) | Discover and create the people who publish markets and economics knowledge (traders, PMs, investors, CEOs, economists, professors, authors, regulators) before crawling their content, then find and queue their channels, accounts, sites and papers |
| [`person-explorer`](../.agents/skills/person-explorer/SKILL.md) | Start from one profile URL of a person and complete everything: identify and match the person, find and verify all their places, list every long and short video/post/paper, mine the best content, report what is complete and what is blocked |
| [`person-profiler`](../.agents/skills/person-profiler/SKILL.md) | Build the full profile of one person: find and verify website, social accounts, newsletters, podcasts, courses, books, code, papers and scholar/Wikipedia pages, match each with evidence and confidence, store them as links, aliases and sources |
| [`person-matcher`](../.agents/skills/person-matcher/SKILL.md) | Resolve who is speaking or writing — match channel owners, podcast hosts and guests, authors, commenters and handles across YouTube, X, Reddit, Discord, Substack, forums, books and papers to |
| [`person-skill-synthesizer`](../.agents/skills/person-skill-synthesizer/SKILL.md) | Build or rebuild a person's trading rulebook (overview, setup and screening, entry and execution, trade management, risk and sizing, psychology and review, checklists) from the Knowledge Car |
| [`person-skills-explorer`](../.agents/skills/person-skills-explorer/SKILL.md) | Read, list and compare people's rulebooks stored in the fsh database |

## Loop and growth

| Skill | What it does |
|---|---|
| [`source-explorer`](../.agents/skills/source-explorer/SKILL.md) | Run the fsh exploration loop — take the next items from the explore queue (user seeds, knowledge gaps, people and books mentioned in content, browser history, cross-platform links, sea |
| [`self-improver`](../.agents/skills/self-improver/SKILL.md) | Improve fsh from its own run history |
| [`skill-installer`](../.agents/skills/skill-installer/SKILL.md) | Install a new agent skill into fsh from a link the user pastes |
| [`finsocnet`](../.agents/skills/finsocnet/SKILL.md) | Entry point to fsh, the financial social intelligence system |

## Video and audio

| Skill | What it does |
|---|---|
| [`audio-transcriber`](../.agents/skills/audio-transcriber/SKILL.md) | Transcribe speech to timestamped text with local Whisper (openai/whisper-large-v3-turbo, int8) from a local audio/video file or the address of an audio file |
| [`podcast-explorer`](../.agents/skills/podcast-explorer/SKILL.md) | Find and ingest podcasts on any topic (finance examples such as Chat With Traders, Market Wizards-style interviews, macro shows) |

## Social networks

| Skill | What it does |
|---|---|
| [`bluesky-explorer`](../.agents/skills/bluesky-explorer/SKILL.md) | Explore Bluesky (fintwit traders who moved from X) |

## Writing and communities

| Skill | What it does |
|---|---|
| [`rss-explorer`](../.agents/skills/rss-explorer/SKILL.md) | Follow any RSS or Atom feed on any topic — trader blogs, Ghost/WordPress/Beehiiv newsletters, news sites (CafeF, Vietstock, Reuters sections), YouTube channel feeds — discover a site's feeds |
| [`forum-explorer`](../.agents/skills/forum-explorer/SKILL.md) | Read forums of any engine and any topic — finance examples Elite Trader, BabyPips, Futures.io, Forex Factory, Trade2Win, F319 (Vietnam), and any Discourse, XenForo, vBulletin or phpBB forum |
| [`stackexchange-explorer`](../.agents/skills/stackexchange-explorer/SKILL.md) | Search and read Stack Exchange Q&A — Quantitative Finance (quant), Personal Finance & Money (money), Stack Overflow (backtesting, pandas, trading APIs), Economics, Cross Validated (stats) an |
| [`hackernews-explorer`](../.agents/skills/hackernews-explorer/SKILL.md) | Search Hacker News stories and read full comment trees on any topic (quant, market structure, fintech and trading-system discussions included) via the Algolia HN API, and store them as FinSo |

## Web

| Skill | What it does |
|---|---|
| [`web-reader`](../.agents/skills/web-reader/SKILL.md) | Read a public web page over plain HTTP and extract clean article text, tables and comments; discover a site's RSS feeds and outbound links |
| [`document-reader`](../.agents/skills/document-reader/SKILL.md) | Read local or downloaded documents — PDF books and papers (with OCR for scanned pages), EPUB, DOCX, HTML, Markdown and text, including chat exports from Zalo/WhatsApp/Telegram saved as text |

## Research and code

| Skill | What it does |
|---|---|
| [`paper-code-explorer`](../.agents/skills/paper-code-explorer/SKILL.md) | Search Hugging Face Papers and read arXiv papers (q-fin, stat.ML, cs.LG) by their number for papers on any topic with open-source code (quantitative finance and trading included), read abstracts and AI summ |
| [`research-explorer`](../.agents/skills/research-explorer/SKILL.md) | Search academic and practitioner research on any topic beyond arXiv |
| [`github-explorer`](../.agents/skills/github-explorer/SKILL.md) | Explore GitHub repositories on any topic (trading strategies, backtests and quant research included) |

## Closed

These ways are closed. The sites warn against automated reading or need a login, or the skill belonged to the earlier way of logging in. Each of the skills only says so, until 2027-06-30, so that an old link or queue item gets a clear answer. What was stored of these platforms stays: it is listed, searched, cited and mined as before. `fsh site list` shows the sites; you can turn one on yourself, and then [a locked session](sessions.md#an-agent-reads-for-you) reads it, with none of these skills.

- **Sites:** `annas-archive-explorer`, `discord-explorer`, `facebook-explorer`, `google-searcher`, `instagram-explorer`, `linkedin-explorer`, `medium-explorer`, `reddit-explorer`, `sec-edgar-explorer`, `seekingalpha-explorer`, `stocktwits-explorer`, `substack-explorer`, `telegram-explorer`, `threads-explorer`, `tiktok-explorer`, `tradingview-explorer`, `web-searcher`, `x-explorer`, `youtube-extractor`
- **Tools:** `agent-browser`, `session-bridge` (now `fsh site import`, which only the user types, see [Sessions](sessions.md)), `platform-skill-builder`, `reverse-anything`

Skills from other people go through `skill-installer` (quarantine, scan, review of every file, your confirmation, lock file `config/skills.lock.json`); see [Operations](operations.md#installing-third-party-skills).
