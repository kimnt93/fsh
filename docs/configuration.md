# Configuration

No credentials anywhere: you log in yourself, in a [browser window](sessions.md) of fsh. Its profile, `~/.local/state/fsh/browser`, has no setting. Copy `.env.example` to `.env` to change defaults.

## Environment (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_BACKEND` | `sqlite` | `sqlite` or `postgres` (also `postgresql`, `pg`): [where the knowledge is kept](#the-database) |
| `DATABASE_DIR` | `~/.lazyquant/db` | SQLite: the folder of the database file `fsh.db` |
| `DATABASE_DSN` | — | the address of the database: `postgresql://user:password@host:5432/lazyquant`, or `sqlite:////full/path.db` |
| `POSTGRES_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_DB`, `_SSLMODE` | `localhost`, `5432`, `lazyquant`, —, `lazyquant`, — | the server in single values, when `DATABASE_DSN` names none |
| `FSH_HOME` | see [Home folder](#home-folder) | the folder of everything else fsh writes; when it is set, also of the database |
| `FSH_DB` | — | the database file alone; a relative path counts from the checkout |
| `KNOWLEDGE_DB_PATH`, `FINSOCNET_ROOT` | — | old settings, still read: the database file, and the folder that holds `data/` |
| `FSH_RUN_ID` | — | run id used by write commands when `--run` is absent |
| `FSH_SEALED_DIR` | — | only for `fsh skill gate`: the folder of the hidden cases, and of `uses.json`, which counts how often they were used. It is refused inside a checkout, inside the home folder, or when others can open it. Set it for that command alone, and keep a backup of it that no agent finds ([Skills](skills.md#the-gate-when-a-changed-version-counts)) |
| `FSH_LOG_LEVEL` | `INFO` | stderr log level |
| `FSH_UI` | — | `1` = terminal view instead of JSON for every command |
| `FSH_EMBED_PROVIDER`, `FSH_EMBED_MODEL` | from `config/embedding.yaml` | `fastembed` or `hashing` (offline, no model); model id, one that fastembed loads from huggingface.co |
| `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | large-v3-turbo / auto / int8 | local speech-to-text (the only other model scripts run) |
| `BROWSER_PROFILE_DIR`, `AGE_IDENTITY_FILE` | `data/browser-profile`, `~/.config/finsocnet/age_identity.txt` | the earlier way of logging in. Only `fsh home move` and `fsh browser doctor` still read them, to name what was left there |

fsh sends no key, token or mail address to any source. A `STACKEXCHANGE_KEY`, `GITHUB_TOKEN` or `OPENALEX_MAILTO` of an earlier version is ignored.

The other old names `FINSOCNET_…` of the `FSH_…` settings are still read; the new name wins, and an empty value counts as not set. `FINSOCNET_HOME`, which the slash commands use, names the checkout, never the data.

## The database

Everything that fsh knows is in one database: a SQLite file, which is there without any setting, or a PostgreSQL server of yours. The commands and their answers are the same. `fsh home` says which one is used and why; `fsh kb doctor` also says when another one is there, too.

`dth`, `hph` and `fsh` read the same variables, and each has a file or a schema of its own. None touches what belongs to another: fsh refuses a file that holds the tables of another tool, before it writes anything.

### SQLite

The file is the first of these. fsh looks, and makes, moves or copies nothing by that:

1. `--db <file>` of a command, whatever the settings say
2. `DATABASE_DSN` with `sqlite:///relative.db` or `sqlite:////full/path.db`
3. `FSH_DB`, then `KNOWLEDGE_DB_PATH`
4. `knowledge.db` in the home folder that `FSH_HOME` or `FINSOCNET_ROOT` names
5. `fsh.db` in `DATABASE_DIR`
6. `~/.lazyquant/db/fsh.db`, when it is there
7. `knowledge.db` in the older home folder (`data/` of the checkout, `~/.local/share/fsh`), when it is there
8. a new `~/.lazyquant/db/fsh.db`

So a database that you have had for longer stays in use where it is, and you need no setting. When there is one at 6 and one at 7, the one at 6 is used and `fsh kb doctor` names both. A new folder is open to you alone (0700), a new file too (0600), with its `-wal` and `-shm` and its backups. What exists keeps its mode.

### PostgreSQL

```bash
export DATABASE_BACKEND=postgres
export DATABASE_DSN='postgresql://lazyquant:<password>@localhost:5432/lazyquant'
fsh kb init
```

| | |
|---|---|
| **The server** | PostgreSQL 16 or newer, a database with the encoding UTF8. No extension is needed. The order of the server's language does not matter |
| **What fsh makes** | the schema `fsh` with its tables, and one more login (below). It touches no other schema |
| **The first time** | `fsh kb init`. Every other command says that no store is there; nothing is made because fsh has looked |
| **An existing SQLite store** | is not copied to the server. It stays where it is and is used again without `DATABASE_BACKEND` |
| **The password** | write `#`, `/`, `?`, `@` and `%` in an address as `%23`, `%2F`, `%3F`, `%40`, `%25`. `~/.pgpass` works, too. fsh shows it in no answer, error or log. `--db` takes no address, because every program of the computer could read it there. In a setting for a path, a host, a user or a name an address is an error |
| **An address for the other database** | is not used: `DATABASE_BACKEND` alone decides, and `fsh kb doctor` says so |
| **Backups** | are yours to make: `pg_dump --schema=fsh --format=custom --file=<file>`. `fsh kb backup` answers `UNSUPPORTED`, and `fsh kb migrate` makes no copy there and says so ([Operations](operations.md#a-store-on-a-server)) |
| **Speed** | a command in a new process needs about a quarter of a second more, and the [helper process](cli.md#the-helper-process) saves it for reading ones. With SQLite nothing of this is loaded |

**In a container** the start does the same `fsh kb init`, and `fsh kb migrate` when that fails. What they answer, with the login that is made, or the reason why not, stands in `docker compose logs worker`, without a password. When both fail, the container does not start its command.

**The login for the questions of an agent.** `fsh query` takes SQL. On a server the only sure way to keep [locked texts](sessions.md#an-agent-reads-for-you) out of the answer to an agent is a login that cannot read them. So `fsh kb init` and `fsh kb migrate` make `fsh_reader_<database>`; they say so before they do it and again in the answer. It may read the views `fsh.fsh_ask_…` and the tables without such texts, it writes nothing, makes nothing and inherits nothing. Its password comes from yours by calculation and is stored nowhere.

- It needs a user that may make logins (`CREATEROLE`) and a password in the settings. With `~/.pgpass`, `trust`, `peer` or a certificate fsh makes no login. Then an agent's `fsh query` is refused with the reason, and everything else works.
- After you have changed your password, an agent's `fsh query` is refused until you give `fsh kb migrate` again.
- To remove it, connected to that database as the user of the settings: `GRANT "fsh_reader_lazyquant" TO CURRENT_USER WITH INHERIT TRUE; DROP OWNED BY "fsh_reader_lazyquant"; DROP ROLE "fsh_reader_lazyquant";`. The next `fsh kb migrate` makes it again when it can.

## Home folder

`fsh home` prints the folder in use, and why: the place of the models, pictures, backups and files of agents. It is the first of:

1. `FSH_HOME`
2. `data/` under the old `FINSOCNET_ROOT`
3. `data/` of the checkout that the code runs from, when it holds a `knowledge.db`
4. `~/.local/share/fsh`

The current folder never matters. `data/…` in a setting, a path or a stored row stands for the home folder, wherever it is. Files that fsh wrote beside a database elsewhere (`KNOWLEDGE_DB_PATH`) are looked for in the home folder: when they are in the checkout's `data/`, which holds no `knowledge.db`, set `FSH_HOME` to it.

`fsh home move --to <folder> [--from <folder>]` copies the data: a backup first, then every file; the row counts of all tables are compared, and the database appears at the new place last, as `knowledge.db`, also when it was `~/.lazyquant/db/fsh.db`. The answer names both files and says which one is used from now on. A database on a server stays there, and only the files are copied. The old files stay as they are, and nothing at the new place is overwritten. `browser-profile/` and `sessions/` are left behind, because they may hold a login. Stop everything that writes to the database first; afterwards set `FSH_HOME` as the answer says.

## `config/`

| File | Content |
|---|---|
| `sources.yaml` | the one list of what fsh may read: every open source with its hosts and limits, and every site with a warning. Its head explains the fields. fsh always reads the list of its own package; no setting names another one ([Exploring](exploring.md#respectful-by-default)) |
| `forums.yaml` | forums the adapter already knows (any other forum is detected from the page) |
| `embedding.yaml` | provider, model (`BAAI/bge-small-en-v1.5`), query/doc prefix, batch size, cache dir (default `data/models`, in the home folder). After a change of the model: `fsh kb embed sync` ([Search](search.md#how-matching-works)) |
| `sites/<name>.yaml` | recipes of readers that were built for your own sites. No new ones are built; the file keeps what such a reader stored readable |
| `skills.lock.json` | skills of others that an earlier fsh has installed into this checkout. Nothing writes it any more; `fsh install` leaves the ones that it names alone |

## Outside the home folder

| File | Content |
|---|---|
| `~/.local/state/fsh/sources.db` | when each open source was asked, which one is closed for a day, and what each robots.txt says. One file per user of the computer: two home folders share the limits |
| `~/.local/state/fsh/browser/` | the browser profile with your logins, and `sites.db`: which sites you turned on, and the steps used there ([Sessions](sessions.md)) |

No backup and no `fsh home move` copies them.

## Data layout (the home folder)

`knowledge.db` (+ WAL), when the database is here · `backups/` (those of a database elsewhere lie beside it) · `raw/` (original responses, so content can be re-parsed) · `records/` (ContentRecords) · `media/` (`persons/`, `sources/` pictures) · `models/` (embedding model, fetched once from huggingface.co) · `work/<run>/` (agent scratch files) · `sessions/`, `browser-profile/` (of an earlier version, not used any more) · `skill-staging/`, `skill-backups/` · `inbox/documents/`.
