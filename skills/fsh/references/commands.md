# The commands in one table

`fsh <group> <verb>`; `fsh kb <group> <verb>` is the same command. **W** writes and needs `--run`. `fsh <group> --help` has every option.

| Group | Commands |
|---|---|
| the store | `init`, `migrate [--dry-run]`, `backup [--to F]`, `doctor [--repair-fts]`, `stats`, `audit [--limit N]`, `query --sql "SELECT …"`, `schema [--table T]`, `prune [--dry-run]`, `fsh home` |
| `run` | `start --skill S --goal G --harness H --model M [--parent R]`, `end --run R --outcome success\|partial\|failed\|aborted [--stats JSON]`, `list [--since 7d]` |
| `search`, `card` | `search "<words>" [--types cards,persons,skills]`; `card search --query-card F \| --text Q [--mode auto\|lexical\|semantic\|hybrid]`, `get ID [--citations --links --history --why --as-of DAY]`, `list`; W: `update`, `merge`, `retire`, `undo`, `link`, `unlink`, `quote` |
| `citation`, `decision` | W: `citation attribute ID --person P --role R --confidence C`; `decision list [--reviewed none]`, W: `decision review ID --verdict agreed\|overturned` |
| `vocab` | `lookup "<phrase>"`, `list`, `export`; W: `add`, `update`, `merge` |
| `content` | `get ID`, `list [--status S --platform P --type T --search T]`; W: `add`, `claim`, `done`, `fail`, `link-duplicate` |
| `source` | `get`, `list [--no-person --search T --kind K]`; W: `upsert`, `cursor` |
| `person` | `candidates`, `get`, `list`, `cards`, `coverage`, `classes`, `merges`, `link list`, `appearance list`, `avatar list`; W: `match`, `upsert`, `alias add`, `link add`, `appearance add`, `avatar add\|fetch`, `merge` |
| `review` | `list --type contradiction`, W: `decide ID --type contradiction`. Questions about people: `fsh agent people`, then the user |
| `rulebook` | `get P [--category C] [--render markdown]`, `list`; W: `upsert` |
| `graph`, `timeline` | `graph <card\|person\|term\|content>:<id> [--depth 1\|2]`, `timeline <the same>` |
| `queue`, `seen` | `queue list`, `seen check\|list\|stats`; W: `queue add\|next\|update\|remove`, `seen mark` |
| `gap`, `lesson`, `feedback`, `history` | `list`; W: `gap add\|update`, `lesson add\|update`, `feedback add\|handle`, `history mark` |
| `embed` | `status`, `sync`, `query --text T` |
| reading | `fsh read <source> search\|profile\|list\|fetch <what> [--ingest]`, `fsh read --item N`, `fsh explore add <what>`, `fsh site list\|steps\|warning\|off` |
| locked sessions | `fsh agent read\|cards\|people\|run --for 30m`, `fsh agent check\|sessions`, `fsh site learn <site>` |
| are the cards right | `fsh improve status`, `fsh improve next`; W: `fsh improve judge`, `fsh improve resume <source>` |
| skills | `fsh skill list`, `fsh skill show <skill>` |

**`TEXT_LOCKED` for you:** `content view`, `chunks` and `search`, everything of `translate`, `card validate`, `candidates` and `commit`, and `review decide --type person`; `review list --type person` says only how many wait. A locked session does this work.

**Only the user, in a terminal of their own:** `fsh site on|import|logout|resume|allow|add`, `fsh persons review`, `fsh forget`, `fsh skill activate|gate`, `fsh improve take-back`, `fsh review decide --type sample`, and taking a link, an account or a "not the same person" back.
