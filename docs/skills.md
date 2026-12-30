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

Four of the skills have a folder `session/`. Its pages are all that a [locked session](sessions.md#an-agent-reads-for-you) is told: `cards.md`, `read.md` and `learn.md`, `people.md` and `review.md`, and `judge.md`. They decide what gets into your store, so fsh keeps them in the database, with a version: the first 12 characters of a SHA-256 over the pages.

```bash
fsh skill list                       # the skills, the version their sessions follow, and whether another one waits
fsh skill show fsh-cards             # all versions, with their state and the reason
fsh skill activate fsh-cards         # you alone, in a terminal: follow the pages that came with this fsh from now on
fsh skill gate fsh-cards             # you alone, in a terminal: which mistakes a changed version could repair
```

- **A changed page changes nothing by itself.** The first version ever seen becomes active. Every later one waits as a draft, whoever changed the page: an update of fsh, you, or an agent that has written into the folder. The commands that start a session say so.
- **Two things make a draft active:** you, with `fsh skill activate`, or the record of a [passed gate](#the-gate-when-a-changed-version-counts) that came with the pages (`fsh-cards` and `fsh-people`). A version that was in use before never comes back by its record, only by you.
- **Every new card names its version.** `fsh card get <id> --why` shows it for each quote. What a person writes by hand in a terminal says `by-hand`.
- **A version can stop.** When too many of its checked cards were wrong, or when you take back what it has made, it is `frozen`: it stores nothing more, also in a session that is under way, until you activate it again ([Are the cards right?](improving.md)).
- **A session that has begun may finish.** When you activate another version meanwhile, its cards are stored with the version that it began with. Every session that starts later follows the new one, and the old one stores nothing in a new run (`CONFLICT`).

## The gate: when a changed version counts

`fsh skill gate` compares the changed pages of `fsh-cards` or `fsh-people` on this computer with the version that your sessions follow. It is for whoever develops the skills and holds a set of hidden cases; as a user of fsh you need it only when you change these pages yourself. **Only you start it,** in a terminal that no agent program has started, and you type the name of the skill. An agent gets the command to show you, and nothing else.

```bash
export FSH_SEALED_DIR=<folder of the hidden cases>   # yours alone (0700), outside of every checkout and of the home folder of fsh
fsh skill gate fsh-people                            # the mistakes that can be named; starts nothing
fsh skill gate fsh-people --mistake 41               # says what it will send and to whom, waits for the name, then runs
fsh skill gate fsh-cards --first                     # a version that has none before it: the open cases alone
```

It does three things, one after the other, and stops at the first that fails:

| Part | The changed version passes when | It costs |
|---|---|---|
| **The mistake:** one answer of an agent that you have marked wrong, 9 times with each version | the version in use repairs it at most 2 times of 9, the changed one at least 7 times. A mistake that the version in use repairs 3 times is no steady one, and you may name another; 3 for one changed version, each once | at most 18 sessions |
| **The open cases** of `evals/` | it falls by at most 2.0 points. After a larger fall both versions do them twice more, and the mean of the three counts | one session for each case (`fsh-cards`) or for 15 questions (`fsh-people`); results of a version are kept and used again |
| **The hidden cases,** at least 60 | of 100 cases it loses at most one more than it wins, no card of it is invalid, and it is not more than 2 in 100 below the first version that was measured on them | one use of at most 10 for a set |

**Where mistakes come from.** For `fsh-people`: an answer of an agent that you corrected in `fsh persons review`. For `fsh-cards`: a card that you marked wrong in a [sample](improving.md). For a card the gate asks you once what would have been right, and refuses an answer that the wrong card meets as well.

**What it sends.** The text or the question with the mistake, the open cases and the hidden ones go to the provider of the program that you have chosen. The gate names it, and the number of sessions, before the first one.

**What stays.** Totals: a record in `evals/gates/` for the pull request, and in your store one row for each named mistake with its key and its counts. No case and no single result is in an answer, a log, the record or a file outside of the folder. While a use is running nobody is told its numbers.

**The uses are counted in `uses.json`,** in the folder of the hidden cases. A use counts before its first session, and it is the same use when it goes on after a break: type the same command again. Two gates at once are two uses. How one knows that the other still lives: each holds a lock on a file of its own, `gate-<number>.lock`, which the system lets go when the process ends, however it ends. When `uses.json` is damaged, or is missing although its lock is there, no gate starts: put back a copy, or write new hidden cases. When you delete the whole folder and lay it anew, the count begins anew, too; nothing can hold that.

**When something changed in between.** The gate reads both versions once, at the start. A page that you change while it runs is another version, for another gate. With another program, model or set a use that broke off is not gone on with; it stays counted, and a new one begins. But two versions that have an ended use with one program, model and set are not measured with another, because all uses of the same two are added up.

**What the record can and cannot do.** It counts for the store when it is whole, belongs to exactly the version in use and the one on the disk, and every rule holds for its numbers, worked out again. A record is a file, though: whoever can write into the folder of fsh can write one with invented numbers that fit together, and a changed page beside it. That is the same person or agent that could change the code of fsh. `fsh skill show <skill>` says why a version is active (`its gate has passed`), and `fsh skill activate <skill> <version>` takes you back.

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
