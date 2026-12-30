# Operations

## Database

```bash
fsh kb doctor [--repair-fts]       # integrity, FTS, foreign keys, orphans, migrations
fsh kb backup [--to path]          # a consistent copy (backups/ in the home folder); --to refuses a file that exists, a link too
fsh kb migrate [--dry-run]         # applies pending migrations; a backup is taken first
fsh kb stats --ui
fsh home                           # which folder and database are used, and why
fsh home move --to <folder>        # copies them; the old files stay (Configuration, "Home folder")
```

### A store on a server

With `DATABASE_BACKEND=postgres` ([Configuration](configuration.md#postgresql)) the same commands do the same, but for these:

| Command | On a server |
|---|---|
| `fsh kb init` | makes the schema `fsh` and the login for the questions of agents. It says so first |
| `fsh kb backup` | `UNSUPPORTED`. `pg_dump --schema=fsh --format=custom --file=<file>` makes a copy, `pg_restore` brings it back; then `fsh kb migrate`, because logins are in no such copy |
| `fsh kb migrate` | makes no copy first and says so: make one yourself. All steps of one migration are one transaction |
| `fsh kb doctor` | names the server and its version, and why an agent cannot ask in SQL, when it cannot |
| `fsh forget` | the same, and [what it cannot reach](forget.md#what-it-cannot-reach) is more |
| `fsh home move` | copies the files; the database stays |
| `fsh query` | one SELECT in the words of PostgreSQL; the functions of SQLite that fsh uses are there, too |
| `fsh eval` | scores in a file of its own in a temporary folder, as always; it touches nothing on your server |

One command writes at a time, as in a file: another one waits up to 10 seconds. Reading waits for nobody. When the server is away, a command says so with exit 5 and changes nothing; when it is back, the next one works, with the helper process and without.

Migrations are numbered files in `migrations/` (`.sql` or `.py`), and those for a server in `migrations/postgres/`, which begins with `019`, applied in one transaction with a foreign-key check, never edited after release. The current set: `001`–`003` (v1 → v2 schema and legacy mapping), `004` (embeddings, translations, visited items, person images), `005` (source pictures), `006`–`007` (profile fields and links of people), `008` (search at full size), `010` (leases), `011` (whom a text means, the review list and its decisions: new tables only), `012` (merges with their undo, `forget`), `013` (support), `016` (what the browser has read: one new table), `017` (what an agent proposes about a person: three new columns, no row changed), `019` (the sessions of agents). The v1 data is kept in `legacy_*` tables until you approve dropping them ([`specs/09-checklist.md`](../specs/09-checklist.md) §3).

## Health of the knowledge

- `kb embed status` — vectors per kind, pending rows, other models.
- `kb translate detect-pending --by-source` — contents whose language nobody decided yet (they are not embedded).
- `kb gap list` — questions the base could not answer; `kb queue list` — what exploration will do next; `kb seen stats` — what explorers looked at.
- `kb decision list --reviewed none` — dedup decisions nobody re-checked.
- `fsh review list --type contradiction` — cards that say the opposite of each other; `fsh audit` counts them, and the active cards without a live quote (must be 0).
- `fsh persons review` — whom a text means, for you alone; `fsh audit` says under `people_review` how many questions wait for an agent and for you, your minutes of the last 7 days, and how often each model was right ([People](persons.md#the-review-list)).

## Evaluation

Golden sets in `evals/` (transform 30 cases, dedup 40, search 30, attribution 15). The agent produces outputs with the *current* skill instructions, then:

```bash
fsh eval prepare transform --out data/work/<run>/eval_inputs/
fsh eval score transform --outputs data/work/<run>/eval_outputs/ --out report.json
fsh eval score search --outputs <dir> --search-mode hybrid      # embeds the fixture with the configured model
```

Targets: transform validity 100 %, recall ≥ 0.80, precision ≥ 0.75; dedup accuracy ≥ 0.85, wrong-merge ≤ 0.03; search recall@10 ≥ 0.80; attribution ≥ 0.85. Baseline outputs and scores of 2026-10-28 are in `evals/baseline/` and `specs/improvements/eval-2026-10-28/`; they were produced by the author of the cases, so they are a regression baseline, not independent evidence.

## Looking after the store

Skill [`fsh-improve`](../skills/fsh-improve/SKILL.md) (`/finsocnet:improve`): says what is due next (`fsh improve next`), looks at failed runs, lessons, feedback, gaps and the vocabulary, judges a sample of dedup decisions again, and applies **reversible data fixes** (`kb card merge|retire|update|link|unlink` — each snapshots to `card_history`, undo with `kb card undo`; `kb card quote`, undone by the opposite call) What should be otherwise in a skill or a script it writes down as a **lesson** (`fsh lesson list`). It changes no skill: that is work on fsh itself, on a branch of the repository ([how](../.agents/skills/fsh-contributing/changing-a-skill.md)). Which [version of its instructions](skills.md#versions-what-a-session-follows) a session follows, only you decide.

## Harnesses

`fsh install claude|omp|pi|hermes|codex|openclaw|shared|all [--uninstall]` gives an agent program two things: a copy of the six [skills](skills.md), and the slash commands (`/finsocnet`, `:search`, `:card`, `:person`, `:strategy`, `:compare`, `:explore`, `:explore-step`, `:explore-person`, `:mine`, `:gaps`, `:improve`, `:feedback`, `:skills`) in its own form, from `commands/*.md`. OMP and Pi get the commands alone. Some programs load skills only when a session begins.

Give it again after every update of fsh. fsh keeps a list of what it made (`~/.config/finsocnet/installed.json`), with a checksum for each slash command, and each copy of a skill holds `.fsh.json` with one for every file. So it knows its own files, and changes only those:

| It finds under the name of a skill or a slash command | It does |
|---|---|
| nothing | puts the copy there |
| its own copy, unchanged | brings it to the version of today |
| its own copy, in which you have changed a file | leaves all of it, and names the files and the command that replaces it: `fsh install claude --replace fsh-cards`. That one moves your files to `~/.config/finsocnet/replaced/` first |
| its own slash command, or the extension of OMP and Pi, which you have changed | the same: `fsh install claude --replace finsocnet:search`, and `--replace finsocnet` for `/finsocnet` and the extension |
| a slash command of an earlier version of fsh, which kept no checksums | moves it to `~/.config/finsocnet/replaced/` when it is not the one of today, because nobody can tell whether you have changed it. One line says so for all of them |
| a link of an earlier version of fsh | takes it away, also when it leads nowhere any more. One line names all of them |
| a file, a folder or a link that fsh did not make | leaves it, and says so |

`--uninstall` takes away what is on the list and unchanged. What you have changed stays, and a line names it; a slash command of an earlier version goes to `replaced/`, as above. An install that was broken off is finished by the next one.

**Skills of others.** Until migration 020 fsh could install skills of other people into its own checkout. It does not any more: an agent program has its own way. Those that you have stay where they are, their links too, and `config/skills.lock.json` still names them, so that `fsh install` leaves them alone.

## Backups and the legacy data

Take a backup before anything bulk: `kb backup`. Deleting `legacy/` and dropping the `legacy_*` tables waits for your approval of [`specs/improvements/legacy-conversion.md`](../specs/improvements/legacy-conversion.md).
