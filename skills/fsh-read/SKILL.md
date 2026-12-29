---
name: fsh-read
description: Bring new texts into fsh from podcasts, blogs and feeds, forums, web pages, papers, books, GitHub, Hacker News, Stack Exchange, Bluesky, PDFs and recordings, and from sites the user has turned on, and look after the queue of what to read next. Use for a link, a file, a feed, "read this", "what is new from …", "find material on <topic>", "transcribe this", or an explore step.
license: MIT
---

# fsh-read

You choose what is worth reading and give the order; a script of fsh fetches and stores it. In a checkout every command begins with `uv run fsh`. What holds everywhere, such as that you see no word of a stored text, stands in the skill `fsh`.

## Three ways to a text

| The text is | Command | What you get |
|---|---|---|
| at an open source, or a file | `fsh read <source> fetch "<address>" --ingest --run R` | id, title, address, day, number of segments |
| at a site with a warning that the user has turned on (`fsh site list` says `on`) | `fsh agent read <site> "<what to read, in your own words>" --run R` | numbers and codes; a locked session reads |
| an item of the queue | `fsh read --item <id> --ingest --run R`, or `fsh agent read --item <id> --run R` for such a site | the same |

[Which source reads which address](references/sources.md), with one page of steps for each. The four words are the same everywhere: `search` finds, `profile` tells who it is, `list` names what a source has published, `fetch` reads one.

- `--ingest` stores. `--enqueue` puts what `list` names into the queue. `--catalog` stores every item of the list by its title alone, so the whole inventory is there. `--new-only` hides what was read or left aside before.
- `--save-cursor` with `--enqueue` or `--catalog` keeps how far a feed, a podcast, Hacker News, Bluesky, Stack Exchange or GitHub was read: the next `list` brings only what is new.
- fsh waits by itself between two requests, asks robots.txt first and keeps the limits of the source. Never send a request of your own to a source to be faster.

**Closed sites.** X, Reddit, YouTube, LinkedIn, Facebook and Substack are off until the user turns them on: they type `fsh site on <site>` themselves, after they have read its warning. Others, such as Instagram, TikTok, Medium or the result pages of search engines, are read by nobody here. Keep such a link as a fact about the person, set the queue item to `skipped` with the reason `closed site`, and look for no other way.

## Read something the user names

1. `fsh run start --skill fsh-read --goal "<what>" --harness <your program> --model <your model>` gives `R`.
2. `fsh seen check "<address>"`: was it read before? Then it is there already.
3. Find the source in [sources](references/sources.md) and run `fetch … --ingest --run R`. A whole channel, feed or blog: `profile … --ingest`, then `list … --catalog --enqueue --save-cursor --run R`, and fetch what it is known for first.
4. Read `warnings` (`truncated`, `cap_reached`, `partial`) and pass them on. Nothing is left out in silence.
5. Turn it into cards: skill `fsh-cards`. In short `fsh agent cards <content id> --run R`.
6. Who published it? Skill `fsh-people`. A source without a person is worth less.
7. `fsh run end --run R --outcome success|partial|failed --stats '{"fetched": 3, "cards": 11}'`.

## One step through the queue

It can be repeated, and several agents can do it at the same time.

1. `fsh queue next --limit 5 --run R` gives items that are yours for 30 minutes; every write with `--run R` begins them anew. Items that belong to a session are left out here; `fsh queue list` shows them.
2. For each item: read it as above. Then
   - **fetch:** make cards of it at once, or leave it `new` for the next `fsh agent run`;
   - **list:** what does not belong here gets `fsh seen mark --key <id> --status skipped --note "<why>" --run R`, and never comes back;
   - **profile:** a person's page goes to `fsh-people`; a good source goes on with `list`;
   - **search:** put the promising results into the queue, each with a reason of one line.
3. `fsh queue update <id> --status done|failed|deferred|skipped [--retry-after S] [--error "<why>"] --run R`. `CONFLICT`: another run has it now; leave it. What you do not get to goes back with `--status pending`.
4. Exit 3: `skipped`. Exit 4: `deferred` with `retry_after_sec`. Exit 5: `failed`. `AGENT_REFUSED` or `AGENT_MISSING`: tell the user, who chooses a program with `fsh agent use`.
5. When it touched an open gap, search again with the Query Card of the gap. A good answer: `fsh gap update <id> --status filled --filled-by <card ids> --run R`.

`fsh agent run --for 30m` does all of this alone while nobody watches: a text without cards, an item of the queue, questions about people, in turn.

## Fill the queue

| From | How |
|---|---|
| the user | `fsh explore add "<address, @name, person or words>"`; with `--person` it is somebody's page, for `fsh-people` |
| gaps | `fsh gap list --status open`, one to three searches for each: `fsh queue add --target "<words>" --target-kind query --origin gap --origin-ref gap:<id> --reason "<why>" --run R` |
| places of a known person | `fsh queue add --target "<address>" --target-kind url --origin person_crosslink --origin-ref person:<id> --action crawl_source --reason "<who and what>" --run R` |
| sources that go on | `fsh source list`, then `list … --enqueue --save-cursor` for what was not looked at for a day (social) or a week (blogs, forums) |
| the user's own history | `fsh history pending`, then `fsh history mark` |

Priority from 0 to 1: the user 0.95 · a gap that was asked twice 0.85 · an open gap 0.75 · something new from a person whom many cards name 0.7 · a book or paper that somebody cites 0.6 · another place of a known person 0.55 · a result of a search 0.3 to 0.5.

**A topic** has no limits: any field, language or country. Look for it with your own web search and with `search` at the sources that fit, take the places with many different authors, not the biggest ones, and put them into the queue. [Recipes](references/playbooks.md) for a list of people, a channel, books, papers, officials.

## When a site looks different

`LAYOUT_CHANGED`: nothing was stored. `fsh site learn <site>` lets a locked session find its posts again, and proposes the marks to the user. An open source that changed: `fsh lesson add --skill fsh-read --kind platform_change --observation "<source, command, what it says>" --run R`.
