# 15 — Terminal view (`--ui`) and the dashboard

The CLI is the interface: JSON by default, a human view with `--ui`. `fsh dashboard` serves **one local page for the owner, and no API for others** (ADR-016).

## 1. `--ui` (terminal view)

- Global flag, accepted by every command of `fsh` and by every platform script (`output.take_ui` strips it from `argv`; `output.begin()` strips it from `sys.argv`). `FSH_UI=1` turns it on for a session.
- Without it every command prints exactly one JSON envelope (00 §3). With it the same `data` is drawn by `fsh/core/ui.py` (rich): a ranked table for `kb search`, tables for `card search`, `list`, `items`, panels for `card get` and `person get`, key/value blocks for stats, a generic table/tree for anything else; warnings in yellow; failures in a red panel with the hint. **Exit codes are unchanged.**
- `fsh search "<english text>" --ui` is the shortcut for `kb search`.

## 2. The dashboard (`fsh dashboard`)

| Part | Where |
|---|---|
| the command, the server, the list of questions | `fsh/commands/dashboard.py` |
| the screens, their states and pictures, the types of the answers (`src/contract/fsh.ts`) | `web/src/` |
| the page on the real commands: client, key, cleaning of texts | `web/live/` |
| the built page, committed and part of the wheel | `web/dist/` |

**Addresses.** `GET /` and every address of a screen: the page. `GET /<file>`: a file of `web/dist`, read once at the start. `POST /api/open` with the header `X-Fsh-Code`: the key, once. `GET /api/<name>?…` with the header `X-Fsh-Key`: the answer of a reading command, as its JSON envelope, with the header `X-Fsh-Asks-As: person|agent`. The names are those of `QUESTIONS` and `OWN`; every value is matched as a whole, an unknown name, a value given twice or an empty one is refused.

| Status | When |
|---|---|
| 200, 400, 404, 409, 500 | the command answered; its exit code 0, 2 or 6, 5, 8, any other |
| 403 `LOGIN_REQUIRED` | no key, a wrong one, two of them; a code that was used |
| 405, 501 `UNSUPPORTED` | another method |
| 400, 414, 431 `USAGE` | no request of a browser, or a question with a body |
| 421 `URL_REFUSED` | another name than `127.0.0.1:<port>` |
| 409 `CONFLICT` | the code of fsh has changed since the start |

**Rules** `DSH-R1` to `DSH-R7`, in `logic.json` word for word, each with a planted fault that its check notices.

**The page** asks the helper process through the server; a search that nobody waits for any more is ended. It draws every text as text, takes invisible and turning characters out in one place for all answers, and opens only `http` and `https` addresses. Its policy allows scripts, styles, fonts and questions from its own address and nothing else.

## 3. Acceptance

`tests/unit/test_ui.py` (flag stripping, JSON default is one object, rendering, failure exit code, platform items). The dashboard: `tests/dashboard/` (server and rules), `npm --prefix web test`, `make -C web verify` (every state at every width as in `web/look.json`), `make -C web live` (every screen on the real commands in Chromium and Firefox, as the owner and as an agent, and a walk over the types of the answers), `bench/dashboard.py --check` (a card through the server at most 10 ms slower than through the helper alone, size L).
