# CLI reference

Entry point: `fsh` (`uv run fsh …` in a checkout); `finsocnet` is the old name of the same program, until 2027-06-30. **The CLI is the only interface**: `fsh dashboard` serves one [local page](dashboard.md) to its owner, which asks these commands, and there is no API for others. A [helper process](#the-helper-process) makes reading commands fast.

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
| 2 | usage, `RUN_REQUIRED`, `UNSUPPORTED` · `TEXT_LOCKED`: an agent asks for [words of a stored text](sessions.md#an-agent-reads-for-you) · `URL_REFUSED`: fsh does not read this address, and the message says why · `CLICK_REFUSED`: fsh does not press this |
| 3 | `LOGIN_REQUIRED` / `LOGIN_EXPIRED` / `CHECKPOINT`: the site wants a login, the login has ended, or it wants a check; stop that platform and tell the user · `SITE_OFF` / `SITE_STOPPED`: only the user turns a site on or goes on after a stop |
| 4 | `RATE_LIMITED`: the source said slow down · `BUDGET_EXHAUSTED`: its requests of the hour or day are used · `LIMIT_REACHED`: the steps of 24 hours on a site are used · `SITE_BUSY`: another run has its page, or three are open. Wait `retry_after_sec` |
| 5 | not found (also: host does not resolve) |
| 6 | validation failed (cards, recipes, translations…); `LAYOUT_CHANGED`: a site looks different, and nothing was stored |
| 7 | `BROWSER_MISSING`, `BROWSER_UNAVAILABLE`: `fsh browser doctor` names what is missing · `GUARD_OFF`: the check of the requests failed its test, and no page was opened |
| 8 | conflict (merged target, another version of the instructions is active, …) |

## `--ui`: a terminal view for people

Add `--ui` to **any** command to draw the same data as tables and panels instead of JSON (exit codes stay the same). `FSH_UI=1` makes it the default for a shell session.

```bash
fsh search "why do options lose value" --ui
fsh kb card get 8 --ui
fsh kb person get tom-dante --ui
fsh kb stats --ui
fsh read hackernews search "pairs trading" --limit 5 --ui
```

## Runs and writes

`kb run start` returns a run id; every write command takes `--run <id>` (or `FSH_RUN_ID`); without it: exit 2 `RUN_REQUIRED`. End with `kb run end --run R --outcome success|partial|failed --stats '{…}'`.

## The commands of the database

`fsh <group> <verb>` and `fsh kb <group> <verb>` are the same command with the same answer: `fsh card get 8`, `fsh kb card get 8`. Two names differ: a person's rulebook is `fsh rulebook …` (`fsh kb skill …` still works; `fsh skill` is about [the skills of fsh](skills.md#versions-what-a-session-follows)), and `fsh feedback <type> <id> <+1|-1>` is the short form, while `fsh feedback add|list|handle` is the group.

| Group | Commands |
|---|---|
| database | `init`, `migrate [--dry-run]`, `backup [--to]`, `doctor [--repair-fts]`, `stats`, `prune` |
| `run` | `start`, `end`, `list` |
| `content` | `add`, `get`, `view`, `chunks`, `list`, `claim`, `done`, `fail`, `link-duplicate`, `search` |
| `source` | `upsert`, `get`, `list`, `cursor` |
| `vocab` | `lookup`, `add`, `update`, `merge`, `list`, `export` |
| `card` | `validate`, `candidates`, `commit`, `search [--mode]`, `get [--as-of D] [--why]`, `list`, `update`, `quote`, `merge`, `link`, `unlink`, `retire`, `undo`; every card comes with its [support](support.md) |
| `citation`, `decision` | `citation attribute`; `decision list`, `decision review` |
| `person` | `candidates`, `match`, `upsert [--update]`, `alias add`, `link add`, `appearance add`, `get`, `list`, `cards`, `merge [--undo]`, `merges`, `avatar add|fetch|list`; `link remove`, `appearance remove`, `alias remove --platform` and `remove` of a person with a tie are [for you alone](persons.md#taking-an-account-a-link-or-a-person-away) |
| `review` | `list --type person`, `decide`: [whom a text means](persons.md#the-review-list); `--status owner --blind` as you see the questions before you answer, `--status settled --by owner` what you have answered; `--type contradiction`: [two cards that say the opposite](support.md#contradictions); `--type sample`: [cards to check](improving.md#your-answer), whose answers only you store |
| `rulebook` (`kb skill`) | `upsert`, `get [--render markdown]`, `list` (person rulebooks) |
| `queue`, `gap`, `history` | the exploration loop: `queue add|next|update|list|remove` ([who works on what](exploring.md#who-works-on-what)), `gap add|list|update` |
| `seen` | `check`, `mark`, `list`, `stats` — visited items ([Exploring](exploring.md)) |
| `embed`, `translate` | `embed status|sync|query`; `translate detect-pending|set-language|pending|put|get` ([Search](search.md)) |
| `search` | unified search over cards, content, persons, rulebooks |
| `graph`, `timeline` | `graph <node> [--depth 1\|2] [--limit N] [--from D] [--to D]`, `timeline <node>`: [who says what, and how it changed](graph.md) |
| `lesson`, `feedback` | the improvement loop ([Operations](operations.md)) |
| `improve` (not below `kb`) | `status`, `next`, `judge`, `resume <source>`, and for you alone `take-back <what> [--undo]`: [are the cards right?](improving.md) |

Use `fsh <group> --help` for flags. Files passed with `--file` may be `-` for stdin; nothing else reads stdin. `--db <file>` names another database than the one `fsh home` shows.

**For an agent outside a session** `content view`, `chunks` and `search`, `translate` and all below it, `card validate`, `candidates` and `commit`, and `review decide --type person` answer `TEXT_LOCKED`, before anything is opened. The hint names the session that does the work. Every other command answers without the words of a text ([Sessions](sessions.md#an-agent-reads-for-you)).

### How fast they start

A command loads only its own group (`fsh/commands/<group>.py`), and the libraries for vectors, settings and JSON Schema only when it uses them.

```bash
python bench/cli_speed.py --check help,cold      # the help in 60 ms; a card, a person, a word search in 120 ms each (medians)
python bench/cli_speed.py --check cold --beside hph   # on a busy machine: at most 1.35 times as long as hph in the same rounds
python bench/cli_speed.py --check ci             # part of `make verify`: a card in at most 7 times what Python alone needs to start
python bench/cli_speed.py --check warm,first    # with the helper process: a card, a person in 40 ms, a search by meaning in 50 ms; the first search by meaning without it in 800 ms
```

The benchmark uses a temporary home folder with invented data. `warm` and `first` need the real model: they copy it from `--models` and never download it. Do not run the benchmark beside tests or builds.

### The helper process

The first reading command starts a helper process, the daemon, which keeps the model and the vectors in memory and answers the next ones. You need not know about it: the output and the exit code are the same with and without it (only `elapsed_ms` differs), and whenever it is missing, busy, too slow or from another version of the code, the command does the work itself.

```bash
fsh daemon status      # does it run, what has it answered, how much memory does it use, why does none run
fsh daemon stop        # ends it after the answers it is giving; the next reading command starts a new one
FSH_NO_DAEMON=1 fsh …  # without it; in the environment or in .env for good
```

- **Only reading commands** go to it (`READS` in `fsh/run.py`); every write runs in the command itself. The helper embeds new cards, people and rulebooks of `knowledge.db` in the home folder a few seconds after they were written, and it recounts the common words. It writes nothing else, and it opens no network connection.
- **One per home folder:** `<home>/run/fsh.sock`, and one of its own for each server, `fsh-<number>.sock`; it answers only a command with the same settings of the database, and no file, name or message of it holds a password. Folder 0700, socket 0600. It answers only processes of the same user, whatever the mode of the socket is. There is none on macOS and Windows, and none when the path of the socket is longer than 100 bytes.
- **It ends** after 30 minutes without a question (`FSH_DAEMON_IDLE_SEC` names other seconds), when the code or the home folder changes, and with `fsh daemon stop`. A killed one leaves nothing that has to be tidied up. A command tries to start one at most every 30 seconds.
- **It is told who asks.** The words of stored texts go to you and not to an agent, whoever has started the helper ([Sessions](sessions.md#an-agent-reads-for-you)).
- **Not longer than 10 s:** the command connects within 100 ms or not at all, waits 10 s for the answer, and then does the work itself.
- **Without it, though they read:** a relative time such as `--since 7d`, `query` with a date or time function of SQL, a `--db` that is shortened to `--d`, and everything while the old `FINSOCNET_ROOT` points to another folder: the helper has another clock reading and environment.

## Other commands

| Command | Where | Purpose |
|---|---|---|
| `fsh eval prepare|score|run` | server | golden sets: `eval score search --search-mode lexical|semantic|hybrid`; `eval prepare people`, `eval score people [--check]` measure who is linked to whom ([how](../evals/README.md)) |
| `fsh audit [--limit N]` | server | completeness and provenance report (cards without a fetched source or a live quote, open contradictions, thin links, people without cards, per-person backlog, todo list; how many questions about people wait, your minutes for them, and how often agents were right) |
| `fsh explore add <url|@handle|person|query> [--person]` | server | seed the exploration queue (`--person`: the URL is a person's profile, skill `fsh-people` completes everything about them); `core/dispatch.py` says which source it belongs to |
| `fsh persons review`, `fsh feedback` | server | you decide whom a text means, question after question, in a terminal (`--list` only shows them; `--answers '…'` stores what you have answered on the [page Review](dashboard.md#answering-in-review); [People](persons.md#the-review-list)); rate an answer or card |
| `fsh forget content:<id>|person:<id>` | the user, in a terminal | delete a text or a person for good, and never read them again ([Forgetting](forget.md)) |
| `fsh dashboard [--port N]` | the computer of the user | your knowledge in the browser, on this computer alone; it prints a link that works once and runs until Ctrl-C ([Dashboard](dashboard.md)) |
| `fsh daemon status|stop` | server | the [helper process](#the-helper-process) that answers reading commands fast |
| `fsh read <source> search|profile|list|fetch <what> [--ingest]` | server | the readers of the open sources, with [these options](#the-readers); `fsh read` alone names the sources ([Exploring](exploring.md#respectful-by-default)) |
| `fsh site list|steps|warning|off` | where the browser runs | the sites with a warning: which are on, the steps used, what the site says, and under `layout` whether fsh still finds its posts; `off` turns one off ([Sessions](sessions.md#sites-with-a-warning)) |
| `fsh site learn <site> [--run N]` | where the browser runs | a locked session in which an agent program points at posts, and fsh works out the marks of a site that looks different; it stores nothing ([Sessions](sessions.md#when-a-site-looks-different)) |
| `fsh site on|import|logout|resume|allow|add` | the user, in a terminal of their own | turn a site on under its warning, bring a login or delete it, go on after a stop, allow one more list, add a site; each wants the name of the site typed, and none runs below an agent program |
| `fsh agent read <site> "<what>"|read --item <id>|cards <content id>|people|run --for 30m` | where the browser runs | an agent program without a shell reads a page or a stored text and stores posts and cards; the answer holds numbers and codes ([Sessions](sessions.md#an-agent-reads-for-you)) |
| `fsh agent check [program]|use <program> [--model m] [--key-from VARIABLE]|sessions` | where the browser runs | try whether a program can be locked, choose one, see the last sessions |
| `fsh browser install [--yes]` | where the browser runs | loads the Firefox of fsh once, after a yes ([Sessions](sessions.md#the-browser)) |
| `fsh browser doctor` | where the browser runs | starts it once in an empty folder, names what is missing and what earlier versions left; changes nothing |
| `fsh install <harness|all> [--uninstall] [--replace <name>|all]` | where a harness runs | a copy of the six skills, and the slash commands ([Operations](operations.md#harnesses)) |
| `fsh skill list|show <skill>` | server | the skills, and the version of its instructions that a session follows ([Skills](skills.md#versions-what-a-session-follows)); `fsh skills` is the old name of the first |
| `fsh skill activate <skill> [version]` | the user, in a terminal of their own | the version that the sessions follow from now on |
| `fsh skill gate <skill> [--mistake N|--first]` | the user, in a terminal of their own | whether changed pages of `fsh-cards` or `fsh-people` repair a mistake and are not worse than the version in use; without a number it lists the mistakes ([Skills](skills.md#the-gate-when-a-changed-version-counts)) |
| `fsh stats` | server | counts and distributions, as JSON like every command; for people `fsh stats --ui`, or `fsh` alone for a short summary |
| `fsh strategy <person>` | server | a person's rulebook as text |

## The readers

Same contract everywhere (details: [Exploring](exploring.md)):

```bash
fsh read <source> search "<query>" [--limit N] [--since YYYY-MM-DD] [--new-only] [--run R]
fsh read <source> profile <handle-or-url> [--ingest --run R]          # avatars are downloaded with --ingest
fsh read <source> list <what> [--limit N] [--cursor C] [--save-cursor] [--enqueue] [--catalog] [--new-only] --run R
fsh read <source> fetch <url-or-id> [--ingest --run R] [--full]       # --full: the whole text, for you alone
fsh read --item <number> [--ingest --run R]                           # an item of the queue, by the reader that fits
```

Some sources have a word of their own: `feed discover`, `page discover`, `forum detect`, `github tree`, `arxiv trending`, `document scan`, `podcast transcribe`.

`--save-cursor` with `--enqueue` or `--catalog` makes the next `list` bring only what is new ([Exploring](exploring.md#only-what-is-new)). `--no-track` leaves the visited table alone; `--format text` pretty-prints the JSON.
