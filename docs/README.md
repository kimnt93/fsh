# fsh documentation

fsh is an agent-operated knowledge network: scripts fetch, store, validate, search and score; **your AI harness is the only model** and does all reading, judging, translating and writing. Everything lives in one SQLite file, or on a PostgreSQL server of yours.

| Read this | When you want to |
|---|---|
| [Install](../INSTALL.md) | install, check, upgrade and remove fsh, or let your agent do it |
| [Getting started](getting-started.md) | install, create the database, run the first fetch → mine → search |
| [Concepts](concepts.md) | understand contents, Knowledge Cards, persons, the agent's role and the data flow |
| [CLI reference](cli.md) | find a command, read the JSON envelope, use `--ui`, understand exit codes |
| [Search](search.md) | search by keyword and meaning, filter by data type, translate questions and knowledge |
| [Exploring](exploring.md) | discover people, communities, channels and threads on **any topic**; visited tracking |
| [Agent guide](agent-guide.md) | rules, what "done" means and the audit, for any agent that explores or fills the store |
| [Support](support.md) | read how well a card is supported, take a quote back, decide a contradiction |
| [Graph and timeline](graph.md) | see who says what, who agrees and disagrees, and how the support changed month by month |
| [People and pictures](persons.md) | persons, appearances, rulebooks, avatars and other images |
| [Skills](skills.md) | the six skills, which version of its instructions a session follows, and where the skills of before went |
| [Your login and the browser](sessions.md) | bring the login of a site to fsh, load its browser, turn sites on and off, and what this does not protect against |
| [Are the cards right?](improving.md) | judge a sample of the cards, see what follows when a version is wrong too often, take back what it has made, read a paused source again |
| [Dashboard](dashboard.md) | `fsh dashboard`: your knowledge in the browser, who sees what, a tunnel from another computer |
| [Configuration](configuration.md) | `.env`, `config/*.yaml`, budgets, the embedding model |
| [Operations](operations.md) | backups, migrations, health checks, evaluation, looking after the store, installing for an agent program |
| [Troubleshooting](troubleshooting.md) | exit codes in practice, common failures and what to do |

Design and decisions (the *why*, normative detail, acceptance tests): [`specs/`](../specs/README.md). Agent rules: [`AGENTS.md`](../AGENTS.md).

## Three rules to remember

1. **Scripts never call an LLM and never decide.** They fetch, store, validate, search, score. An agent reads and judges (ADR-002), finds the language and translates: the words of strangers in a [locked session](sessions.md#an-agent-reads-for-you), everything else in the program that you chat with.
2. **One store.** Relational tables, a word index for keywords, a vectors table for meaning ([ADR-001, ADR-009, ADR-017](../specs/README.md)): one SQLite file, which `fsh kb backup` copies, or a [PostgreSQL server](configuration.md#postgresql).
3. **Nothing is ignored and nothing is deleted.** Everything fetched is stored; duplicates are linked, merged with history, never erased. Only you can [forget](forget.md) a text or a person.
