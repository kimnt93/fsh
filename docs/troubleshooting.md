# Troubleshooting

Always read `error.hint` in the JSON envelope first; `--ui` shows it in a red panel.

| You see | Cause | Do |
|---|---|---|
| exit 2 `RUN_REQUIRED` | a write without a run | `kb run start …`, pass `--run <id>` (or `FSH_RUN_ID`) |
| exit 3 `WITH_USER` | the login window is open, so the agent has no browser | finish and close the window; nothing is lost |
| exit 4 `RATE_LIMITED` | a budget or the site said slow down | wait `retry_after_sec`; the explore queue defers the item. |
| exit 5 "cannot reach … ERR_NAME_NOT_RESOLVED" | the host does not resolve | check the URL |
| exit 6 `VALIDATION_ERROR` | cards, recipes, translations or records failed validation | `error.details` lists every problem with its JSON path; fix them all, then resend (commits are idempotent) |
| exit 7 `BROWSER_MISSING` | no Chrome, no sandbox or no screen on this computer | `fsh browser doctor` names what is missing and what to do |
| "the site does not show this to fsh" | the page needs a login, or the site refused | leave it, and note it as blocked; fsh works around no check |
| exit 8 `CONFLICT` | target merged/retired, skill folder exists, run already claimed | re-run candidates for that card; `--force` for scaffold; stop if another run has the content |
| search finds nothing by meaning | no embeddings yet, or the content has no language | `kb embed status`; `kb embed sync`; `kb translate detect-pending --by-source` |
| warning "no card embeddings for model …" | model changed or never synced | `kb embed sync` (the old model's vectors stay) |
| first semantic query is slow | the ONNX model loads once per process | expected; the web UI keeps nothing between calls, so the first call of a cold server is slowest |
| model download fails | no network or disk | free ~0.5 GB, set `FSH_EMBED_PROVIDER=hashing` meanwhile (keyword-like, offline) |
| `no such table: seen_items` / `no such column: avatar_url` | database not migrated | `fsh kb migrate` (backup is taken first) |
| `kb card commit` item `error` | e.g. a `related` decision without `links` | read every `results[].status`, fix, commit again; only then `kb content done` |
| platform returns empty lists after a site change | the site changed its pages | record it as a `platform_change` lesson |
| avatars missing for someone | no own profile was ingested | `profile <handle> --ingest`, link the source to the person, `kb person avatar fetch` |
| web UI shows "Failed to execute CLI command" | `uv` not on the server's `PATH`, or no database | start the UI from the repo root; `fsh kb doctor` |

Tests: `uv run pytest` (offline; `-m live` for real sites). The tests in `tests/canary/` start the installed Google Chrome with its sandbox on pages of their own; without Chrome, Xvfb or x11vnc they are skipped, and the last line says so.
