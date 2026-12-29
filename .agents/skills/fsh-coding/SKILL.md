---
name: fsh-coding
description: The rules for writing or changing code of fsh — a command of the database, a read or a write, the helper process, opening the database, a new column, a migration, a request to a site, output and exit codes, start time, the page of the dashboard, a skill script. Open it before you change Python, SQL or TypeScript of fsh. For developing fsh, not for using it.
license: MIT
metadata:
  author: finsocnet
  version: "1.0.0"
---

# Writing code of fsh

The hard rules in [`AGENTS.md`](../../../AGENTS.md) and in [`specs/README.md`](../../../specs/README.md) §4 hold for code, too. This page has what they mean for a change. Conventions of Python, the envelope, ids, times and paths: [`specs/00-conventions.md`](../../../specs/00-conventions.md).

## A command of the database

- The commands are one module per group in `fsh/commands/`.
- **`READS`** (`fsh/run.py`) lists the commands that change nothing. A new command goes in only if that is so. One that writes a file, hands out work or repairs is a write.
- **Several callers in one process:** `run()` answers them side by side. So no `print`, `os.environ`, `os.chdir` or state in a module below it.
- **The helper process** (`fsh/daemon.py`, `fsh/commands/daemon.py`) must give the same answer as the command alone. Whatever else a reading command takes from its process goes into `Ctx` or into `alone()`.
- **Every script answers with one JSON envelope** and the exit codes in `AGENTS.md`; logs go to stderr. A write asks for `--run`.
- When a command changes, the skill that names it changes with it.
- **What an agent outside a session gets** is decided for each new command, or a test fails: `SHUT` in `fsh/commands/_call.py`, or an answer without a word of a stored text.

## The database

- A command opens it only with `outside.opened` or `outside.opened_to_read` (`fsh/core/outside.py`): they decide what an agent may see.
- **A new column that holds text** goes into `outside.COLUMNS`; a test fails until you decide. Every text column has its place in `forget.COLUMNS`, too.
- The schema changes only with a numbered migration (`migrations/NNN_*.sql|py`), after a backup. A released migration is never edited. From `019` on it stands in `migrations/postgres/` with the same number, too: [`specs/01-database.md`](../../../specs/01-database.md) §1.4.
- **One statement for both databases.** Write it once, in the words of SQLite, through `fsh.core.db`; import neither `sqlite3` nor `lite` or `pg` for it. Give every list an ORDER BY that decides alone, name every column of a GROUP BY, make a number of what comes out of JSON with `CAST`, and put a write whose error you catch into `savepoint(conn, …)`. What differs: [`specs/01-database.md`](../../../specs/01-database.md) §1.3.
- No row of contents, segments, citations or decisions is deleted: use the status. Only `fsh forget`, given by the user, deletes.
- No script writes to `knowledge.db` with raw SQL; it goes through the functions of `fsh.core` or the `kb` commands.

## Sites, logins and strangers

- Every request goes through `fsh/core/http.py`, with the limits of `config/sources.yaml` and the robots.txt. No way around a limit, a check or a block, and no message that proposes one.
- A browser is started only in `fsh/browser/`, with its sandbox and without an open port. It only reads.
- An agent program is started only in `fsh/agent/`.
- Cookie values and tokens are never printed, logged or stored outside the folder of the login.
- What only the user may do wants a terminal that no agent program has started (`fsh/core/caller.py`, `fsh/core/user_cli.py`).
- No setting, variable or test hook in the product turns a check off.

## Start time

- Import a heavy library inside the function that needs it.
- Measure with `python bench/cli_speed.py --check help,cold`.

## Old names

The command `finsocnet` and the settings `FINSOCNET_…` and `KNOWLEDGE_DB_PATH` still work. The new names win.

## The page of the dashboard

It is in `web/` ([`web/README.md`](../../../web/README.md)). Its built form `web/dist` is committed: run `make web-build` after a change. After a change of a command that the page asks, run `make -C web live`.

## Skills and their folders

- `skills/` holds only skills for using fsh, `.agents/skills/` only skills for developing it. No name stands in both, and no link leads from one to the other.
- Every command and path that a text names exists; `tests/unit/test_skill_folders.py` and `tests/unit/test_repo_invariants.py` look.
- `fsh install` changes only what it made itself (`fsh/installer.py`).
- A skill of somebody else that an older fsh has installed is never edited in place.
- How a skill for users is changed: [`fsh-contributing`](../fsh-contributing/changing-a-skill.md).
