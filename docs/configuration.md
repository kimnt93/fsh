# Configuration

No credentials anywhere: you log in yourself, in a [browser window](sessions.md) of fsh. Its profile, `~/.local/state/fsh/browser`, has no setting. Copy `.env.example` to `.env` to change defaults.

## Environment (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `FSH_HOME` | see [Home folder](#home-folder) | the folder of the database and everything else fsh writes |
| `FSH_DB` | `<home>/knowledge.db` | the one database; a relative path counts from the checkout |
| `KNOWLEDGE_DB_PATH`, `FINSOCNET_ROOT` | — | old settings, still read: the database, and the folder that holds `data/` |
| `FSH_RUN_ID` | — | run id used by write commands when `--run` is absent |
| `FSH_LOG_LEVEL` | `INFO` | stderr log level |
| `FSH_UI` | — | `1` = terminal view instead of JSON for every command |
| `FSH_EMBED_PROVIDER`, `FSH_EMBED_MODEL` | from `config/embedding.yaml` | `fastembed` or `hashing` (offline, no model); model id, one that fastembed loads from huggingface.co |
| `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | large-v3-turbo / auto / int8 | local speech-to-text (the only other model scripts run) |
| `BROWSER_PROFILE_DIR`, `AGE_IDENTITY_FILE` | `data/browser-profile`, `~/.config/finsocnet/age_identity.txt` | the earlier way of logging in. Only `fsh home move` and `fsh browser doctor` still read them, to name what was left there |

fsh sends no key, token or mail address to any source. A `STACKEXCHANGE_KEY`, `GITHUB_TOKEN` or `OPENALEX_MAILTO` of an earlier version is ignored.

The other old names `FINSOCNET_…` of the `FSH_…` settings are still read; the new name wins, and an empty value counts as not set. `FINSOCNET_HOME`, which the slash commands use, names the checkout, never the data.

## Home folder

`fsh home` prints the folder and the database in use, and why. The home folder is the first of:

1. `FSH_HOME`
2. `data/` under the old `FINSOCNET_ROOT`
3. `data/` of the checkout that the code runs from, when it holds a `knowledge.db`
4. `~/.local/share/fsh`

The database is the first of `--db`, `FSH_DB`, `KNOWLEDGE_DB_PATH` and `<home>/knowledge.db`. The current folder never matters. `data/…` in a setting, a path or a stored row stands for the home folder, wherever it is. Files that fsh wrote beside a database elsewhere (`KNOWLEDGE_DB_PATH`) are looked for in the home folder: when they are in the checkout's `data/`, which holds no `knowledge.db`, set `FSH_HOME` to it.

`fsh home move --to <folder> [--from <folder>]` copies the data: a backup first, then every file; the row counts of all tables are compared, and the database appears at the new place last. The old files stay as they are, and nothing at the new place is overwritten. `browser-profile/` and `sessions/` are left behind, because they may hold a login. Stop everything that writes to the database first; afterwards set `FSH_HOME` as the answer says.

## `config/`

| File | Content |
|---|---|
| `sources.yaml` | the one list of what fsh may read: every open source with its hosts and limits, and every site with a warning. Its head explains the fields. fsh always reads the list of its own package; no setting names another one ([Exploring](exploring.md#respectful-by-default)) |
| `forums.yaml` | forums the adapter already knows (any other forum is detected from the page) |
| `embedding.yaml` | provider, model (`BAAI/bge-small-en-v1.5`), query/doc prefix, batch size, cache dir (default `data/models`, in the home folder). After a change of the model: `fsh kb embed sync` ([Search](search.md#how-matching-works)) |
| `sites/<name>.yaml` | recipes of readers that were built for your own sites. No new ones are built; the file keeps what such a reader stored readable |
| `skills.lock.json` | third-party skills installed through `skill-installer`, with source commit and file hashes |

## Outside the home folder

| File | Content |
|---|---|
| `~/.local/state/fsh/sources.db` | when each open source was asked, which one is closed for a day, and what each robots.txt says. One file per user of the computer: two home folders share the limits |
| `~/.local/state/fsh/browser/` | the browser profile with your logins, and `sites.db`: which sites you turned on, and the steps used there ([Sessions](sessions.md)) |

No backup and no `fsh home move` copies them.

## Data layout (the home folder)

`knowledge.db` (+ WAL) · `backups/` · `raw/` (original responses, so content can be re-parsed) · `records/` (ContentRecords) · `media/` (`persons/`, `sources/` pictures) · `models/` (embedding model, fetched once from huggingface.co) · `work/<run>/` (agent scratch files) · `sessions/`, `browser-profile/` (of an earlier version, not used any more) · `skill-staging/`, `skill-backups/` · `inbox/documents/`.
