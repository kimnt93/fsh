# Troubleshooting

Always read `error.hint` in the JSON envelope first; `--ui` shows it in a red panel.

| You see | Cause | Do |
|---|---|---|
| exit 2 `RUN_REQUIRED` | a write without a run | `kb run start …`, pass `--run <id>` (or `FSH_RUN_ID`) |
| exit 3 `LOGIN_REQUIRED`, `LOGIN_EXPIRED` | the site shows nothing without a login, or the login has ended | tell the user; only they type `fsh site import <site>` ([Sessions](sessions.md#bring-your-login)) |
| `TEXT_LOCKED` | an agent asks for the words of a stored text | an agent uses `fsh agent cards <content id>`; you see the text in your own terminal and in the dashboard |
| `AGENT_REFUSED` | this version of the agent program still had a tool of its own when fsh tried it | `fsh agent check <program>` names it; take another program with `fsh agent use` |
| `AGENT_REFUSED`, "does not say its version"; in `fsh agent check` a program with `"passed": false` and a `reason` | the program is there and could not be tried: it does not start, or it does not answer `<program> --version` within a minute | type `<program> --version` yourself and repair or update the program, or take another one with `fsh agent use` |
| `"stopped": "AGENT_ENDED"`, `"calls": 0`, and a warning that names the program | it ended by itself before its first call, most often because nobody is signed in there. fsh throws away what it prints, so it cannot say more | start the program once yourself and sign in, then give the same command again |
| `"stopped": "AGENT_ENDED"` with calls | the program ended by itself in the middle, without saying that it was done: a limit of its provider, a lost connection, or a fault of the program. What was stored until then stays | give the same command again: it goes on where it stopped. When it happens again, start the program yourself and see what it says |
| `AGENT_MISSING` | no agent program is chosen, it is not in the `PATH`, or the variable of its key is empty | `fsh agent use <program>` |
| "only the user does this, in a terminal" | the command is for the user, and an agent program stands above this terminal, or it is none | the user types it in a terminal that they have opened themselves |
| "does not accept this login" after `fsh site import` | the login had ended, the window was left with a log-out, or the site binds a login to one browser | log in again in a private window, export, and close the window without logging out; an older login is still there |
| exit 2 `URL_REFUSED` | the site has a warning, its robots.txt closes the page, or the address is not a public one; the message says which | leave it, and note it as not readable |
| exit 3 `SITE_OFF`, `SITE_STOPPED` | the user has not turned the site on, or a check stopped it | tell the user; only they type `fsh site on` or `fsh site resume` |
| exit 4 `RATE_LIMITED`, `BUDGET_EXHAUSTED` | the source said slow down, or its requests of the hour or day are used ([Exploring](exploring.md#respectful-by-default)) | wait `retry_after_sec`; the explore queue defers the item |
| exit 8 "the counts and switches in … cannot be used" | the file is damaged, a link, or open to others | fsh sends nothing without it; the owner of the computer looks at the file |
| exit 5 "cannot reach … ERR_NAME_NOT_RESOLVED" | the host does not resolve | check the URL |
| exit 6 `VALIDATION_ERROR` | cards, recipes, translations or records failed validation | `error.details` lists every problem with its JSON path; fix them all, then resend (commits are idempotent) |
| exit 7 `BROWSER_MISSING`, `BROWSER_UNAVAILABLE` | the Firefox of fsh is not loaded, or it did not start as the rules say | `fsh browser install` loads it; `fsh browser doctor` names what is missing |
| exit 7 `BROWSER_UNAVAILABLE`, "this computer was too slow for the browser" | other work took the processors or the memory: Firefox did not start within 150 seconds, or did not ask about the planted request within 45. Nothing was opened, and nothing is wrong with the browser | wait until the other work has ended, then try it again: `fsh browser doctor` starts the browser once |
| exit 7 `GUARD_OFF` | a planted request left the browser without a question to fsh, so no page was opened | leave the browser alone and report it: a bug, or another Firefox than the one fsh was tested with |
| `LAYOUT_CHANGED` | the site looks different, and fsh no longer finds the posts on its pages; nothing wrong was stored | `fsh site steps <site>` says what no longer fits, `fsh site learn <site>` finds the posts again ([Sessions](sessions.md#when-a-site-looks-different)) |
| a list of a site stays empty | the page loads it with a request that fsh stops | the user reads it in `fsh site steps <site>` and may allow it ([Sessions](sessions.md#read-only)) |
| "the site does not show this to fsh" | the page needs a login, or the site refused | leave it, and note it as blocked; fsh works around no check |
| exit 8 `CONFLICT` | target merged/retired, skill folder exists, another run holds the content or the queue item | re-run candidates for that card; `--force` for scaffold; stop if another run has the work: the message says until when |
| exit 8 "lease 2 of run 9 holds it", "nobody was given it" | your 30 minutes were over and another run got the work, or you never claimed it ([Who works on what](exploring.md#who-works-on-what)) | leave it to the other run; else `kb queue next` or `kb content claim` first |
| "handed out 5 times and never finished" | five runs were given the item or content, and none ended it | look at why (`last_error`, `process_error`); then `kb queue update <id> --status pending`, or `kb content claim <id> --reprocess` |
| exit 8 "this database cannot say yet who works on what" | database not migrated | `fsh kb migrate` (backup is taken first) |
| exit 5 "no connection to postgresql://…" | the server is not running, or the settings do not name it; the message says what the server or the driver answered, without the password | start it, look at `DATABASE_DSN` or `POSTGRES_…` ([Configuration](configuration.md#postgresql)); `fsh kb doctor` tries again |
| exit 5 "there is no store of fsh on …" | the server is there, and fsh has made nothing on it yet | `fsh kb init` |
| the container ends at once, or starts again and again | `fsh kb init` and `fsh kb migrate` both failed, so its command was not started | `docker compose logs worker`: the first error is that of `fsh kb init`, mostly the server or its settings |
| "an agent cannot ask this server in SQL" | the login for it is not there, or your password has changed | the hint says what helps, mostly `fsh kb migrate`; every other command works |
| an old store seems empty | another file is used, for example a new `~/.lazyquant/db/fsh.db` | `fsh home` and `fsh kb doctor` name both; set `FSH_DB` to the one that you want |
| search finds nothing by meaning | no embeddings yet, or the content has no language | `kb embed status`; `kb embed sync`; `kb translate detect-pending --by-source` |
| warning "no card embeddings for model …" | model changed or never synced | `kb embed sync` (the old model's vectors stay) |
| first semantic query is slow | the model is loaded, which takes under a second | expected; the [helper process](cli.md#the-helper-process) then keeps it in memory for the command line and the dashboard, until 30 minutes without a question |
| model download fails | no network or disk | free ~0.1 GB, set `FSH_EMBED_PROVIDER=hashing` meanwhile (keyword-like, offline) |
| `no such table: seen_items` / `no such column: avatar_url` | database not migrated | `fsh kb migrate` (backup is taken first) |
| `kb card commit` item `error` | e.g. a `related` decision without `links` | read every `results[].status`, fix, commit again; only then `kb content done` |
| platform returns empty lists after a site change | the site changed its pages | record it as a `platform_change` lesson |
| avatars missing for someone | no own profile was ingested | `profile <handle> --ingest`, link the source to the person, `kb person avatar fetch` |
| the dashboard says "This page has no key", "This link was used already" or "does not answer" | the key of the page is gone, or the command was ended | [Dashboard → When something is wrong](dashboard.md#when-something-is-wrong) |

Tests: `uv run pytest` (offline; `-m live` for real sites). The tests in `tests/browser/` start the Firefox of fsh on an invented site of this computer. They find it where `fsh browser install` has loaded it; `TEST_FIREFOX`, when it is set, names another folder that this command has filled. Without the browser they are skipped, and the last line says so; `BROWSER_TESTS=must` makes that an error.
