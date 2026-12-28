# The page of `fsh dashboard`

Eight screens in every state, and the page that shows them on the real commands. It is built once and committed
(`dist/`), so whoever uses fsh needs no Node. How it is used: [`docs/dashboard.md`](../docs/dashboard.md).

There are two builds of the same screens:

| Build | Is | Made by |
|---|---|---|
| **the page** (`dist/`) | `live/`: the client, the key, the real answers | `make -C web build`, or `npm run build` |
| **the gallery** (`.gallery/`) | the look that the owner has accepted, on an invented store; no part of fsh | `npm run build:gallery` |

```bash
npm --prefix web ci --ignore-scripts && npm --prefix web run dev    # the gallery
```

| Address of the gallery | Shows |
|---|---|
| `/` | the clickable prototype, from the overview on |
| `/?scenario=<name>` | the same with another store or another behaviour: `empty`, `loading`, `slow`, `error`, `large`, `helper-off`, `save-fails` |
| `/?theme=dark` | dark from the start; else the system decides, and the switch in the frame |
| `/gallery` | every state of every screen beside each other, at a width you pick |

**Everything in the gallery is invented:** people, firms, shows, texts, quotes and numbers. The addresses of the sources end in
`.example` and lead nowhere.

## The look

The interface is ink on paper, and **color is evidence**: blue is for a claim, orange against it, the yellow marker
says "look here" (a match, or something that waits for the owner). Buttons, links and navigation have no color, so
these three always mean the same. Red is only for what failed or was stopped.

- **The scale** is what people know the app by: a line with its middle at 50. The same mark stands beside every claim,
  large on its card with one piece for each person, and as the shape of the whole store on the overview.
- **Two voices:** the sans is fsh speaking, the serif is somebody else's words. A quote is always plain text.
- **A ledger, not boxes:** parts are separated by an ink rule; a box holds only one thing among others (a side of a
  question).

## Where things are

| Folder | Holds |
|---|---|
| `design.json` | the screens, their states in one line each, the widths, the clock |
| `src/tokens` | every color, size and font; the only place with raw values |
| `src/primitives` | the parts of the screens; the only place with HTML and CSS |
| `src/contract/fsh.ts` | what the client answers. A walk over these types compares them with the real commands |
| `src/screens` | the screens: a view that draws a state, a reducer that moves it, a hook that asks |
| `src/mocks` | the invented store, worked out as `docs/support.md` says, and its scenarios |
| `src/gallery` | every state of `design.json`, drawn by the screens' own reducers |
| `src/app` | the frame around the screens: addresses, colors, the prototype |
| `live` | what only the page has: `client.ts` asks the server, `answers.ts` keeps the answers that wait for the terminal, `door.ts` keeps the key, `clean.ts` takes invisible and turning characters out of all answers, `types.ts` reads the contract |
| `live/browsers` | the page in Chromium and Firefox on the real commands, on a hostile store (`tests/dashboard/store.py`) |
| `look.json` | the picture of every state at every width, as a sum. A change of the look is a change here |

**No text becomes HTML.** A text from a page of a stranger is drawn as text, and an address opens only through
`TextLink`, which takes `http` and `https`. The linter refuses `innerHTML` and its relatives, and `live/words.test.tsx`
draws every screen with a hostile text in every field.

## Checks

```bash
npm --prefix web test          # unit tests: the store adds up, the reducers, one title in every state, the client, the hostile texts
make -C web live               # the built page on the real commands, in two browsers (needs uv and Docker)
make -C web look               # every picture anew, each compared with look.json
make -C web verify             # all of it but `live`, and: dist/ belongs to its sources, the handoff check, a clean tree
```

The browsers run in the pinned Playwright image (Docker), so the pictures are the same everywhere. They go to
`shots/<width>/<screen>/<state>.png`. On a computer that others use: `make -C web look DOCKER_ARGS="--cpus 4"`. For a
part of the pictures: `make -C web shots SHOTS="e2e/shots.spec.ts --project=mobile -g review"`. After a change of the
look that the owner has accepted: `make -C web look`, look at the pictures it names, then `node e2e/look.mjs --write`.

No screen has a button that turns a site on, logs in, forgets a person or stores an answer. It shows the command, and the owner types it.
`src/screens/review/commands.ts` writes the commands of Review; `live/commands.test.ts` reads them back with bash, dash and
fish, and `live/answers.examples.json` holds lists that the page and the terminal must read alike.
