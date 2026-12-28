# Skills and platforms

Every capability is a skill in [`skills/`](../skills/) (the open [Agent Skills](https://agentskills.io) format). `fsh install` links them into your agent program ([INSTALL.md](../INSTALL.md)). The skills for changing fsh itself are not among them; [`AGENTS.md`](../AGENTS.md#developing-fsh) lists those. Platform skills share one contract (`search`, `profile`, `list`, `fetch`, `--ingest`, `--enqueue`, `--save-cursor`, `--new-only`; see [Exploring](exploring.md)); their code is in `fsh/adapters/`. This page was generated from the skills' own descriptions on 2026-10-28; the SKILL.md of a skill is always the source of truth.

## Knowledge core

| Skill | What it does |
|---|---|
| [`knowledge-db`](../skills/knowledge-db/SKILL.md) | The fsh database CLI (`fsh kb`) over the single SQLite file data/knowledge.db |
| [`knowledge-transformer`](../skills/knowledge-transformer/SKILL.md) | Rewrite financial and trading knowledge from any text (video transcripts, podcasts, posts, comments, chat messages, articles, books, papers, filings, Pine Script or code) into canonical Know |
| [`knowledge-dedup`](../skills/knowledge-dedup/SKILL.md) | Decide whether a new Knowledge Card is the same as, refines, relates to, or contradicts existing cards, and commit the decision atomically so the knowledge base keeps exactly one card per id |
| [`knowledge-search`](../skills/knowledge-search/SKILL.md) | Answer trading and finance questions from the fsh knowledge base with cited Knowledge Cards |
| [`market-idea-miner`](../skills/market-idea-miner/SKILL.md) | Mine one stored content item (video, podcast episode, thread, chat window, article, book, paper, filing, code) end to end |
| [`translator`](../skills/translator/SKILL.md) | Detect the language of stored content and of user questions, and translate everything that is not English into English so it can be embedded and searched. Use whenever a content has no langu |

## People

| Skill | What it does |
|---|---|
| [`people-discoverer`](../skills/people-discoverer/SKILL.md) | Discover and create the people who publish markets and economics knowledge (traders, PMs, investors, CEOs, economists, professors, authors, regulators) before crawling their content, then find and queue their channels, accounts, sites and papers |
| [`person-explorer`](../skills/person-explorer/SKILL.md) | Start from one profile URL of a person and complete everything: identify and match the person, find and verify all their places, list every long and short video/post/paper, mine the best content, report what is complete and what is blocked |
| [`person-profiler`](../skills/person-profiler/SKILL.md) | Build the full profile of one person: find and verify website, social accounts, newsletters, podcasts, courses, books, code, papers and scholar/Wikipedia pages, match each with evidence and confidence, store them as links, aliases and sources |
| [`person-matcher`](../skills/person-matcher/SKILL.md) | Resolve who is speaking or writing — match channel owners, podcast hosts and guests, authors, commenters and handles across YouTube, X, Reddit, Discord, Substack, forums, books and papers to |
| [`person-skill-synthesizer`](../skills/person-skill-synthesizer/SKILL.md) | Build or rebuild a person's trading rulebook (overview, setup and screening, entry and execution, trade management, risk and sizing, psychology and review, checklists) from the Knowledge Car |
| [`person-skills-explorer`](../skills/person-skills-explorer/SKILL.md) | Read, list and compare people's rulebooks stored in the fsh database |

## Loop and growth

| Skill | What it does |
|---|---|
| [`source-explorer`](../skills/source-explorer/SKILL.md) | Run the fsh exploration loop — take the next items from the explore queue (user seeds, knowledge gaps, people and books mentioned in content, browser history, cross-platform links, sea |
| [`self-improver`](../skills/self-improver/SKILL.md) | Improve fsh from its own run history |
| [`skill-installer`](../skills/skill-installer/SKILL.md) | Install a new agent skill into fsh from a link the user pastes |
| [`finsocnet`](../skills/finsocnet/SKILL.md) | Entry point to fsh, the financial social intelligence system |

## Video and audio

| Skill | What it does |
|---|---|
| [`audio-transcriber`](../skills/audio-transcriber/SKILL.md) | Transcribe speech to timestamped text with local Whisper (openai/whisper-large-v3-turbo, int8) from a local audio/video file or the address of an audio file |
| [`podcast-explorer`](../skills/podcast-explorer/SKILL.md) | Find and ingest podcasts on any topic (finance examples such as Chat With Traders, Market Wizards-style interviews, macro shows) |

## Social networks

| Skill | What it does |
|---|---|
| [`bluesky-explorer`](../skills/bluesky-explorer/SKILL.md) | Explore Bluesky (fintwit traders who moved from X) |

## Writing and communities

| Skill | What it does |
|---|---|
| [`rss-explorer`](../skills/rss-explorer/SKILL.md) | Follow any RSS or Atom feed on any topic — trader blogs, Ghost/WordPress/Beehiiv newsletters, news sites (CafeF, Vietstock, Reuters sections), YouTube channel feeds — discover a site's feeds |
| [`forum-explorer`](../skills/forum-explorer/SKILL.md) | Read forums of any engine and any topic — finance examples Elite Trader, BabyPips, Futures.io, Forex Factory, Trade2Win, F319 (Vietnam), and any Discourse, XenForo, vBulletin or phpBB forum |
| [`stackexchange-explorer`](../skills/stackexchange-explorer/SKILL.md) | Search and read Stack Exchange Q&A — Quantitative Finance (quant), Personal Finance & Money (money), Stack Overflow (backtesting, pandas, trading APIs), Economics, Cross Validated (stats) an |
| [`hackernews-explorer`](../skills/hackernews-explorer/SKILL.md) | Search Hacker News stories and read full comment trees on any topic (quant, market structure, fintech and trading-system discussions included) via the Algolia HN API, and store them as FinSo |

## Web

| Skill | What it does |
|---|---|
| [`web-reader`](../skills/web-reader/SKILL.md) | Read a public web page over plain HTTP and extract clean article text, tables and comments; discover a site's RSS feeds and outbound links |
| [`document-reader`](../skills/document-reader/SKILL.md) | Read local or downloaded documents — PDF books and papers (with OCR for scanned pages), EPUB, DOCX, HTML, Markdown and text, including chat exports from Zalo/WhatsApp/Telegram saved as text |

## Research and code

| Skill | What it does |
|---|---|
| [`paper-code-explorer`](../skills/paper-code-explorer/SKILL.md) | Search Hugging Face Papers and read arXiv papers (q-fin, stat.ML, cs.LG) by their number for papers on any topic with open-source code (quantitative finance and trading included), read abstracts and AI summ |
| [`research-explorer`](../skills/research-explorer/SKILL.md) | Search academic and practitioner research on any topic beyond arXiv |
| [`github-explorer`](../skills/github-explorer/SKILL.md) | Explore GitHub repositories on any topic (trading strategies, backtests and quant research included) |

## Closed

These ways are closed. The sites warn against automated reading or need a login, or the skill belonged to the earlier way of logging in. Each of the skills only says so, until 2027-06-30, so that an old link or queue item gets a clear answer. What was stored of these platforms stays: it is listed, searched, cited and mined as before. `fsh site list` shows the sites; you can turn one on yourself, and then [a locked session](sessions.md#an-agent-reads-for-you) reads it, with none of these skills.

- **Sites:** `annas-archive-explorer`, `discord-explorer`, `facebook-explorer`, `google-searcher`, `instagram-explorer`, `linkedin-explorer`, `medium-explorer`, `reddit-explorer`, `sec-edgar-explorer`, `seekingalpha-explorer`, `stocktwits-explorer`, `substack-explorer`, `telegram-explorer`, `threads-explorer`, `tiktok-explorer`, `tradingview-explorer`, `web-searcher`, `x-explorer`, `youtube-extractor`
- **Tools:** `agent-browser`, `session-bridge` (now `fsh site import`, which only the user types, see [Sessions](sessions.md)), `platform-skill-builder`, `reverse-anything`

Skills from other people go through `skill-installer` (quarantine, scan, review of every file, your confirmation, lock file `config/skills.lock.json`); see [Operations](operations.md#installing-third-party-skills).
