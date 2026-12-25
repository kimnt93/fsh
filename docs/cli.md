# CLI reference

Entry point: `fsh` (`uv run fsh …` in a checkout); `finsocnet` is the old name of the same program, until 2027-06-30. Platform skills are scripts in `.agents/skills/*/scripts/` with the same conventions. **The CLI is the only interface**: there is no Python HTTP API; the [web UI](web-ui.md) calls the CLI.

## Output

Every command prints **exactly one JSON object** on stdout:

```json
{"ok": true,  "command": "kb.card.search", "data": {...}, "warnings": [], "meta": {"elapsed_ms": 31}}
{"ok": false, "command": "kb.card.get", "error": {"code": "NOT_FOUND", "message": "card 999 not found", "hint": "...", "retry_after_sec": null}, "warnings": [], "meta": {...}}
```

Logs go to stderr. Read `error.hint` before retrying; `error.details` lists every problem of a validation error at once.

| Exit | Meaning |
|---|---|
| 0 | ok |
| 1 | internal error: record a `script_bug` lesson |
| 2 | usage, `RUN_REQUIRED`, `UNSUPPORTED` |
| 3 | `WITH_USER`: the login window is open; the user closes it · `LOGIN_REQUIRED` / `CHECKPOINT`: the site wants a login or a check; stop that platform and tell the user |
| 4 | `RATE_LIMITED` / `BUDGET_EXHAUSTED`: wait `retry_after_sec` |
| 5 | not found (also: host does not resolve) |
| 6 | validation failed (cards, recipes, translations…) |
| 7 | `BROWSER_MISSING`: `fsh browser doctor` names what is missing |
| 8 | conflict (merged target, existing skill folder, …) |

## `--ui`: a terminal view for people

Add `--ui` to **any** command to draw the same data as tables and panels instead of JSON (exit codes stay the same). `FSH_UI=1` makes it the default for a shell session.

```bash
fsh search "why do options lose value" --ui
fsh kb card get 8 --ui
fsh kb person get tom-dante --ui
fsh kb stats --ui
.agents/skills/hackernews-explorer/scripts/hackernews.py search "pairs trading" --limit 5 --ui
```

## Runs and writes

`kb run start` returns a run id; every write command takes `--run <id>` (or `FSH_RUN_ID`); without it: exit 2 `RUN_REQUIRED`. End with `kb run end --run R --outcome success|partial|failed --stats '{…}'`.

## The commands of the database

`fsh <group> <verb>` and `fsh kb <group> <verb>` are the same command with the same answer: `fsh card get 8`, `fsh kb card get 8`. Two names differ: a person's rulebook is `fsh rulebook …` (`fsh kb skill …` still works, `fsh skill` is not a command), and `fsh feedback <type> <id> <+1|-1>` is the short form, while `fsh feedback add|list|handle` is the group.

| Group | Commands |
|---|---|
| database | `init`, `migrate [--dry-run]`, `backup [--to]`, `doctor [--repair-fts]`, `stats`, `prune` |
| `run` | `start`, `end`, `list` |
| `content` | `add`, `get`, `view`, `chunks`, `list`, `claim`, `done`, `fail`, `link-duplicate`, `search` |
| `source` | `upsert`, `get`, `list`, `cursor` |
| `vocab` | `lookup`, `add`, `update`, `merge`, `list`, `export` |
| `card` | `validate`, `candidates`, `commit`, `search [--mode]`, `get`, `list`, `update`, `merge`, `link`, `unlink`, `retire`, `undo` |
| `citation`, `decision` | `citation attribute`; `decision list`, `decision review` |
| `person` | `candidates`, `upsert`, `alias add`, `appearance add`, `get`, `list`, `cards`, `merge`, `avatar add|fetch|list` |
| `rulebook` (`kb skill`) | `upsert`, `get [--render markdown]`, `list` (person rulebooks) |
| `queue`, `gap`, `history` | the exploration loop: `queue add|next|update|list`, `gap add|list|update` |
| `seen` | `check`, `mark`, `list`, `stats` — visited items ([Exploring](exploring.md)) |
| `embed`, `translate` | `embed status|sync|query`; `translate detect-pending|set-language|pending|put|get` ([Search](search.md)) |
| `search` | unified search over cards, content, persons, rulebooks |
| `lesson`, `feedback` | the improvement loop ([Operations](operations.md)) |

Use `fsh <group> --help` for flags. Files passed with `--file` may be `-` for stdin; nothing else reads stdin. `--db <file>` names another database than the one `fsh home` shows.

### How fast they start

A command loads only its own group (`fsh/commands/<group>.py`), and the libraries for vectors, settings and JSON Schema only when it uses them.

```bash
python bench/cli_speed.py --check help,cold      # the help in 60 ms; a card, a person, a word search in 120 ms each (medians)
python bench/cli_speed.py --check cold --beside hph   # on a busy machine: at most 1.35 times as long as hph in the same rounds
python bench/cli_speed.py --check ci             # part of `make verify`: a card in at most 7 times what Python alone needs to start
```

The benchmark uses a temporary home folder with invented data. Do not run it beside tests or builds.

## Other commands

| Command | Where | Purpose |
|---|---|---|
| `fsh eval prepare|score|run` | server | golden sets: `eval score search --search-mode lexical|semantic|hybrid` |
| `fsh audit [--limit N]` | server | completeness and provenance report (cards without a fetched source, thin links, people without cards, per-person backlog, todo list) |
| `fsh explore add <url|@handle|person|query> [--person]` | server | seed the exploration queue (`--person`: the URL is a person's profile, skill `person-explorer` completes everything about them); the right skill is chosen by `core/dispatch.py` |
| `fsh persons review`, `fsh feedback` | server | resolve uncertain person matches; rate an answer or card |
| `fsh browser doctor` | where the browser runs | starts Chrome once with an empty profile and names what is missing; changes nothing |
| `fsh browser login [<address> …] [--view]` | the user, in a terminal | opens the window in which the user logs in; `--view` shows it to a VNC viewer when the computer has no screen ([Sessions](sessions.md)) |
| `fsh install <harness|all> [--uninstall]` | where a harness runs | slash commands and skill links |
| `fsh stats` | server | counts and distributions, as JSON like every command; for people `fsh stats --ui`, or `fsh` alone for a short summary |
| `fsh skills`, `strategy <person>`, `tui` | server | the installed skills, a person's rulebook as text, a Textual TUI |

## Platform skill scripts

Same contract everywhere (details: [Exploring](exploring.md)):

```bash
S=.agents/skills/<skill>/scripts/<script>.py
uv run $S search "<query>" [--limit N] [--since YYYY-MM-DD] [--new-only] [--run R]
uv run $S profile <handle-or-url> [--ingest --run R]          # avatars are downloaded with --ingest
uv run $S list <source> [--limit N] [--cursor C] [--save-cursor] [--enqueue] [--catalog] [--new-only] --run R
uv run $S fetch <url-or-id> [--ingest --run R] [--full]
```

`--no-track` leaves the visited table alone; `--format text` pretty-prints the JSON.
