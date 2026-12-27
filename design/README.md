# Design

The design of a product's screens, written as a running web app on mock data. It is the reference the developers build
the real apps from; nothing here ships, and nothing here calls a real API.

```bash
npm ci
npm run dev        # the prototype at http://127.0.0.1:3000, the gallery at /gallery
npm test           # the unit tests: mock data, reducers, every state of the gallery
make verify        # the proof: lint, unit tests, build, every state at every width, the handoff check
```

`make verify` takes the screenshots in the pinned Playwright image (Docker), so every machine renders the same pixels,
and runs the check scripts copied into `tools/skills/` from the design-handoff skill.

## Where things are

| Path | What it holds | Ported to the real apps |
|---|---|---|
| [`design.json`](design.json) | every screen, its states and what each one shows; the widths; the mock clock | the list of what to build |
| [`src/tokens/`](src/tokens/tokens.ts) | colours, spacing, type, radii, motion, breakpoints: the only place a value is written | as they are (TypeScript objects) |
| [`src/primitives/`](src/primitives/index.ts) | Screen, Stack, Text, Button, List, Notice and the rest: the only place with DOM elements and CSS | rewritten per platform, same props |
| [`src/screens/`](src/screens/orders/OrderListView.tsx) | each screen as a pure view of its state, and a reducer hook that loads it | views and reducers as they are |
| [`src/contract/`](src/contract/orders.ts) | the types and calls of the API the screens need | the client implements it |
| [`src/mocks/`](src/mocks/api.ts) | seeded data, the mock API, the live feed and the named scenarios | not at all |
| [`src/gallery/`](src/gallery/states.tsx) | every state of every screen, frozen, at `/gallery/<screen>/<state>` | not at all |
| [`e2e/`](e2e/shots.spec.ts) | the screenshots of every state at every width, the accessibility audit, the flows | the flows, as end-to-end tests |

## Rules

- **Tokens only.** No colour, size or font is written outside `src/tokens/`; the check fails a hard-coded one.
- **Screens are portable.** A screen uses primitives, never a DOM element, `className`, `style`, `window` or `document`,
  so it moves to React Native unchanged.
- **Mock data only.** No `fetch`, socket, event source or environment variable; data comes from `src/mocks/` through the
  contract in `src/contract/`.
- **Every state.** Each screen has loading, empty, error, slow, large and realtime (or says in `design.json` why one
  cannot happen), shown in the gallery and screenshotted at every width.
- **Same data every run.** The data is seeded and the clock is fixed at `now` in `design.json`.

Open a state alone at `/gallery/<screen>/<state>`, or the screen with its behaviour at `/?scenario=<name>`
([the scenarios](src/mocks/scenarios.ts)). The screenshots land in `shots/<width>/<screen>/<state>.png`, and CI uploads
them as the `design-shots` artifact.
