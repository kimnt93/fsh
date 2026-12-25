# Configuration

No credentials anywhere: logins go through the [session bridge](sessions.md). Copy `.env.example` to `.env` to change defaults.

## Environment (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `FSH_HOME` | see [Home folder](#home-folder) | the folder of the database and everything else fsh writes |
| `FSH_DB` | `<home>/knowledge.db` | the one database; a relative path counts from the checkout |
| `KNOWLEDGE_DB_PATH`, `FINSOCNET_ROOT` | — | old settings, still read: the database, and the folder that holds `data/` |
| `FSH_RUN_ID` | — | run id used by write commands when `--run` is absent |
| `FSH_LOG_LEVEL` | `INFO` | stderr log level |
| `FSH_UI` | — | `1` = terminal view instead of JSON for every command |
| `FSH_EMBED_PROVIDER`, `FSH_EMBED_MODEL` | from `config/embedding.yaml` | `fastembed` or `hashing` (offline); model id |
| `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | large-v3-turbo / auto / int8 | local speech-to-text (the only other model scripts run) |
| `CDP_URL`, `BROWSER_PROFILE_DIR`, `CHROME_BIN`, `XVFB_DISPLAY` | `http://127.0.0.1:9222`, `data/browser-profile` | the agent browser |
| `FSH_PROXY` | — | egress proxy for HTTP and the browser (e.g. a reverse SSH tunnel to your home IP) |
| `AGE_IDENTITY_FILE` | `~/.config/finsocnet/age_identity.txt` | server private key for session bundles, outside the repo |
| `SEC_USER_AGENT`, `STACKEXCHANGE_KEY`, `GITHUB_TOKEN`, `OPENALEX_MAILTO` | — | optional: only raise public rate limits |
| `FSH_ALLOW_NPX`, `FSH_REA_VERSION`, `FSH_REA_TIMEOUT` | `0`, `6.8.0`, `300` | [REA](reverse-anything.md) |

The other old names `FINSOCNET_…` of the `FSH_…` settings are still read; the new name wins, and an empty value counts as not set. `FINSOCNET_HOME`, which the slash commands use, names the checkout, never the data.

## Home folder

`fsh home` prints the folder and the database in use, and why. The home folder is the first of:

1. `FSH_HOME`
2. `data/` under the old `FINSOCNET_ROOT`
3. `data/` of the checkout that the code runs from, when it holds a `knowledge.db`
4. `~/.local/share/fsh`

The database is the first of `--db`, `FSH_DB`, `KNOWLEDGE_DB_PATH` and `<home>/knowledge.db`. The current folder never matters. `data/…` in a setting, a path or a stored row stands for the home folder, wherever it is. Files that fsh wrote beside a database elsewhere (`KNOWLEDGE_DB_PATH`) are looked for in the home folder: when they are in the checkout's `data/`, which holds no `knowledge.db`, set `FSH_HOME` to it.

`fsh home move --to <folder> [--from <folder>]` copies the data: a backup first, then every file, then the row counts of all tables are compared, and the database appears at the new place last. The old files stay as they are, and nothing at the new place is overwritten. `browser-profile/` and `sessions/` are left behind, because they may hold a login. Stop everything that writes to the database first; afterwards set `FSH_HOME` as the answer says.

## `config/`

| File | Content |
|---|---|
| `platforms.yaml` | per platform: domains, whether a session is required, cookie names, login probe, checkpoint patterns, `refresh_hours` |
| `budgets.yaml` | per platform: `per_minute / per_hour / per_day` and `min/max_delay_ms`; `default` applies to unknown platforms; `probe` is the site-probe budget |
| `forums.yaml` | forums the adapter already knows (any other forum is detected from the page) |
| `embedding.yaml` | provider, model, query/doc prefix, batch size, cache dir ([Search](search.md)) |
| `sites/<name>.yaml` | recipes of your own platforms ([Exploring](exploring.md#new-sites-platform-skill-builder)); the file name is the platform name |
| `skills.lock.json` | third-party skills installed through `skill-installer`, with source commit and file hashes |

## Data layout (the home folder)

`knowledge.db` (+ WAL) · `backups/` · `raw/` (original responses, so content can be re-parsed) · `records/` (ContentRecords) · `media/` (`persons/`, `sources/` pictures) · `models/` (embedding model) · `work/<run>/` (agent scratch files) · `sessions/`, `browser-profile/` · `skill-staging/`, `skill-backups/` · `inbox/documents/`.
