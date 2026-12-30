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

**Rules** `DSH-R1` to `DSH-R12`, in `logic.json` word for word, each with a planted fault that its check notices.

**The page** asks the helper process through the server; a search that nobody waits for any more is ended. It draws every text as text, takes invisible and turning characters out in one place for all answers, and opens only `http` and `https` addresses. Its policy allows scripts, styles, fonts and questions from its own address and nothing else.

### 2.1 Answers of the page (C15)

The page shows, the terminal decides. `fsh persons review --answers '<list>'` takes 1 to 20 answers with one space between two:

`<number>.<mark>=<answer>[/<seconds>]`, where `<answer>` is `same:<person>`, `not-same:<person>`, `new` or `no-person`, and `<seconds>` is 0 to 300, left out when the owner saw the proposal first.

- **The mark** is the first 12 hex digits of SHA-256 over the question as `review list --type person --status owner --blind` shows it, without `points`, `mark` and `proposal`. So it says nothing about a proposal, and an agent gets no question of this list and no mark (04 §9).
- **The order is the safeguard:** the form of the whole list (else exit 6), then who sits there, then each answer in words from the store as it is now, then the word `people`, then one transaction that compares all marks before it stores the first answer. What was typed or pasted before the list stood there is thrown away.
- **An answer that cannot be stored** stands under `failed` with its reason; the others are stored. An answer that says what an earlier one of the list has settled already is no failure.
- **The list of the page** is kept in the storage of the browser, one for each home folder. The page finds out by reading, on each focus, what is stored and what has changed; it believes no button.
- **A contradiction** and "Take it back" are commands of their own. The owner's words are quoted so that bash, dash and fish read the same (`shellWord`), and an option stands before `=`.
- **No words of a stranger** stand in a command that the page shows: only numbers, marks, ids, fixed words and what the owner typed.

### 2.2 Answers about cards (C19)

`fsh review decide --type sample --answers '<list>'` takes 1 to 20 answers, `<number>.<mark>=<answer>[/<seconds>]`, where `<number>` is that of the card in its sample and `<answer>` is `right`, `unclear`, `wrong:quote`, `wrong:condition`, `wrong:person` or `wrong:worthless`. The order of the steps is that of C15, and the word is `cards` (`DSH-R12`).

- **The mark** is the first 12 hex digits of SHA-256 over the card as `review list --type sample` shows it and as it reads in the store now, so an answer about a card that was changed, merged or suspended since is not stored.
- **An answer about a card that was not drawn for the owner** is refused in the words of one that is not there. A second answer about the same card is a new row and counts from then on.
- **The page** asks `samples` (the cards, and when the next are drawn) and `improvement` (`fsh improve status`). It shows no version, no day of the draw, and not that a session has judged the card. Its seconds are kept apart from those of the questions about people.

## 3. Acceptance

`tests/unit/test_ui.py` (flag stripping, JSON default is one object, rendering, failure exit code, platform items). The dashboard: `tests/dashboard/` (server and rules), `npm --prefix web test`, `make -C web verify` (every state at every width as in `web/look.json`), `make -C web live` (every screen on the real commands in Chromium and Firefox, as the owner and as an agent, and a walk over the types of the answers), `bench/dashboard.py --check` (a card through the server at most 10 ms slower than through the helper alone, size L).
