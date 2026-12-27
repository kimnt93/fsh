# The design of the fsh dashboard

Eight screens in every state, as a web app on invented data. It is the design that the owner judges, and what the
real screens are built from. It calls no command, reads no store and loads nothing from another server.

```bash
npm --prefix design ci && npm --prefix design run dev    # http://127.0.0.1:3000
```

| Address | Shows |
|---|---|
| `/` | the clickable prototype, from the overview on |
| `/?scenario=<name>` | the same with another store or another behaviour: `empty`, `loading`, `slow`, `error`, `large`, `helper-off`, `save-fails` |
| `/?theme=dark` | dark from the start; else the system decides, and the switch in the frame |
| `/gallery` | every state of every screen beside each other, at a width you pick |

**Everything in it is invented:** people, firms, shows, texts, quotes and numbers. The addresses of the sources end in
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
| `src/contract/fsh.ts` | what the `fsh` commands answer. Types that end in `Gap` are fields that no command returns yet |
| `src/screens` | the screens: a view that draws a state, a reducer that moves it, a hook that asks |
| `src/mocks` | the invented store, worked out as `docs/support.md` says, and its scenarios |
| `src/gallery` | every state of `design.json`, drawn by the screens' own reducers |
| `src/app` | the prototype: addresses, colors, the frame around the screens |

A screen moves to the real app as it is; the app gives it its router, the real calls of the contract and the theme.

## Checks

```bash
npm --prefix design test       # unit tests: the store adds up, the reducers, one title in every state
make -C design shots           # every state at three widths, light and dark, with the axe audit, and the flows
make -C design verify          # all of it, the handoff check, and a clean tree
```

`make shots` needs Docker: the pictures are taken in the pinned Playwright image, so that they are the same everywhere.
They go to `shots/<width>/<screen>/<state>.png`. On a computer that others use: `make -C design shots
DOCKER_ARGS="--cpus 4"`. For a part of it: `SHOTS="e2e/shots.spec.ts --project=mobile -g review"`.

No screen has a button that turns a site on, logs in or forgets a person. It shows the command, and the owner types it.
