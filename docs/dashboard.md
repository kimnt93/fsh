# Dashboard

What you know, in your browser. One command starts it, and it runs on this computer alone:

```bash
fsh dashboard
```

```
The dashboard runs on this computer. Open this link in your browser:

  http://127.0.0.1:9878/#code=…

The link opens the page in one browser, once. Enter shows a new one. Ctrl-C ends the dashboard.
```

The browser keeps a key, so you can close the page and open `http://127.0.0.1:9878/` again as long as the command runs. Another browser needs another link: press Enter in the terminal. A new start of the command has a new key. `--port` takes another port. fsh does not open a browser by itself.

<img src="assets/dashboard-overview.png" alt="The overview on an invented store: one contradiction waits, the support of seven cards, two questions without a good answer" width="80%" />

The page is part of fsh: no Node, no package and no other server. It loads nothing from the internet, and **it saves nothing**. Where something has to be decided, it shows the command, and you type it.

## The screens

| Screen | Shows |
|---|---|
| **Overview** | what waits for you, how the support of all cards is spread, questions without a good answer, the last runs |
| **Search** | cards, texts, people and rulebooks while you type; filters for the type, the kind, the category, the evidence and the number of people |
| **Card** | the claim, its support month by month, every quote with who said it, when and where, the quotes that were taken back and why, contradictions, related cards |
| **People** | everybody in the store; for one person their cards, rulebooks, links, questions, and whom they agree or disagree with |

<img src="assets/dashboard-card.png" alt="A card of the invented store: the claim, three quotes, and the support of 66 with everybody who counts for or against it" width="80%" />

Graph, Sources, Review and Improvement show a first version; their data follows.

- **Search** finds by keyword at once, and by meaning as well when the [helper process](cli.md#the-helper-process) runs. Words are matched as typed: use English ([Search → Languages](search.md#languages)). Each hit says why it is there. The address holds the words and the filters.
- **Support** is the number of [Support](support.md). With more than 4,000 cards the overview works out its columns from 2,000 of them, spread over the whole store, and says so. The number of one card is always exact.

## Who sees what

The page shows what the one who has started it may see. You see everything in a terminal of your own. Started by an agent program, the page says so and shows what that program sees: the words that the browser has read stay hidden ([Sessions](sessions.md#an-agent-reads-for-you)). This is found out once, at the start, and nothing in the page can change it.

**What stands before it** (ADR-016):

- The server listens at `127.0.0.1` only, and answers only to that name. Another computer cannot reach it, and a web page in your browser cannot either.
- Each question needs the key. The link carries a code that is good for one use, behind the `#`, which no browser sends to a server; the page takes it out of the address before it asks anything.
- A question is one of a fixed list with checked values. None of them changes anything, and no request is written to a log.
- The page runs no script and loads no picture that a text contains. A link opens only when it is an `http` or `https` address, in a new tab, without a word about where it comes from.

**What it cannot do:** a program that runs under your user name can read the storage of your browser, imitate a terminal, or open the database file itself, as before (ADR-007).

## From another computer

The server never listens to the network. When you are logged in with `ssh`, `fsh dashboard` shows the line for a tunnel; type it on your own computer, then open the link there:

```bash
ssh -L 9878:127.0.0.1:9878 <server>
```

In a container the page cannot be reached from outside. Run `fsh dashboard` on the computer itself, with `FSH_HOME` set to the folder that the container uses.

## When something is wrong

| You see | Do |
|---|---|
| "This page has no key" | press Enter in the terminal of `fsh dashboard` and open the new link in this browser |
| "This link was used already" | the same: a link opens one browser, once, and a new one ends the one before |
| "The dashboard does not answer" | it was ended: `fsh dashboard` starts it again |
| "fsh has changed: start the dashboard again" | Ctrl-C in its terminal, then `fsh dashboard` |
| `CONFLICT`, the port cannot be used | another one runs already, or `--port 9879` |
| "The helper process is not running" | nothing is missing; answers take about a second longer, and the search finds keywords only |

Design and rules: [`specs/15-cli-ui-and-web.md`](../specs/15-cli-ui-and-web.md). The page itself is in [`web/`](../web/README.md); `make web-build` builds it again after a change.
