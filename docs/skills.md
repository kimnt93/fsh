# Skills

A skill is a page that tells an agent how to do one kind of work with fsh. There are **six**, in [`skills/`](../skills/); together their names and descriptions take less than 3,000 characters of what an agent always has in mind. The code stands in `fsh/`; a skill holds no script.

| Skill | For |
|---|---|
| [`fsh`](../skills/fsh/SKILL.md) | start here: search, answer with card numbers, names and links, note what is missing, and which skill does what |
| [`fsh-read`](../skills/fsh-read/SKILL.md) | bring new texts in and look after the queue; one page of steps for each source |
| [`fsh-cards`](../skills/fsh-cards/SKILL.md) | start the sessions that make cards; put a card, a quote, a contradiction or a term right |
| [`fsh-people`](../skills/fsh-people/SKILL.md) | find people with their accounts and sources, and whom a text means |
| [`fsh-answer`](../skills/fsh-answer/SKILL.md) | a rulebook, a comparison, both sides of a dispute, how an opinion has changed |
| [`fsh-improve`](../skills/fsh-improve/SKILL.md) | what is due next, a sample of past decisions, taking something back, lessons |

`fsh install <claude|codex|hermes|openclaw|shared|all>` copies them into the folder of your agent program ([Operations](operations.md#harnesses)). The skills for *developing* fsh stand in `.agents/skills/` and are never installed.

## Versions: what a session follows

Three of the skills have a folder `session/`. Its pages are all that a [locked session](sessions.md#an-agent-reads-for-you) is told: `cards.md`, `read.md` and `learn.md`, `people.md` and `review.md`. They decide what gets into your store, so fsh keeps them in the database, with a version: the first 12 characters of a SHA-256 over the pages.

```bash
fsh skill list                       # the skills, the version their sessions follow, and whether another one waits
fsh skill show fsh-cards             # all versions, with their state and the reason
fsh skill activate fsh-cards         # you alone, in a terminal: follow the pages that came with this fsh from now on
```

- **A changed page changes nothing by itself.** The first version ever seen becomes active. Every later one waits as a draft, whoever changed the page: an update of fsh, you, or an agent that has written into the folder. The commands that start a session say so.
- **Every new card names its version.** `fsh card get <id> --why` shows it for each quote. What a person writes by hand in a terminal says `by-hand`.
- **A session that has begun may finish.** When you activate another version meanwhile, its cards are stored with the version that it began with. Every session that starts later follows the new one, and the old one stores nothing in a new run (`CONFLICT`).

## Where the skills of before went

Until migration 020 there were about fifty. Nothing leads from the old names to the new ones but this list; `fsh install` replaces what it had put there.

| Before | Now |
|---|---|
| `finsocnet`, `knowledge-db`, `knowledge-search` | `fsh` |
| `source-explorer`, `audio-transcriber`, `podcast-explorer`, `rss-explorer`, `forum-explorer`, `stackexchange-explorer`, `hackernews-explorer`, `bluesky-explorer`, `web-reader`, `document-reader`, `paper-code-explorer`, `research-explorer`, `github-explorer` | `fsh-read` |
| `knowledge-transformer`, `knowledge-dedup`, `market-idea-miner` | `fsh-cards`; the work itself is done in a session (`fsh agent cards`) |
| `translator` | a session finds the language and gives the English of a text; how to ask in another language stands in `fsh` |
| `people-discoverer`, `person-explorer`, `person-profiler`, `person-matcher` | `fsh-people`; the open questions are answered in a session (`fsh agent people`), then by you |
| `person-skill-synthesizer`, `person-skills-explorer` | `fsh-answer` |
| `self-improver` | `fsh-improve`. How to change a skill stands in `.agents/skills/`, because that is work on fsh |
| `skill-installer` | none: fsh installs no skills of others any more. Those that you have stay where they are |
| `youtube-extractor`, `x-explorer`, `reddit-explorer`, `linkedin-explorer`, `facebook-explorer`, `substack-explorer` | `fsh agent read <site>`, once you have turned the site on ([Sessions](sessions.md#sites-with-a-warning)) |
| `annas-archive-explorer`, `discord-explorer`, `google-searcher`, `instagram-explorer`, `medium-explorer`, `sec-edgar-explorer`, `seekingalpha-explorer`, `stocktwits-explorer`, `telegram-explorer`, `threads-explorer`, `tiktok-explorer`, `tradingview-explorer`, `web-searcher` | none: they were closed, and only said so |
| `agent-browser`, `session-bridge` | `fsh site import`, which only you type |
| `platform-skill-builder`, `reverse-anything` | none; a site of your own: `fsh site add` |

Their scripts became verbs of one command: `skills/<name>/scripts/<script>.py fetch …` is `fsh read <source> fetch …`, and so for `search`, `profile` and `list`. The few that only one of them had are `fsh read document scan`, `fsh read forum detect`, `fsh read github tree`, `fsh read arxiv trending`, `fsh read feed discover`, `fsh read page discover` and `fsh read podcast transcribe`. The old `kb` script is `fsh` itself.
