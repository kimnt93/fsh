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

The page is part of fsh: no Node, no package and no other server. It loads nothing from the internet, and **it saves nothing**. Where something has to be decided, it shows the command, and you paste it into a terminal.

## The screens

| Screen | Shows |
|---|---|
| **Overview** | what waits for you, how the support of all cards is spread, questions without a good answer, the last runs |
| **Search** | cards, texts, people and rulebooks while you type; filters for the type, the kind, the category, the evidence and the number of people |
| **Card** | the claim, its support month by month, every quote with who said it, when and where, the quotes that were taken back and why, contradictions, related cards |
| **People** | everybody in the store; for one person their cards, rulebooks, links, questions, and whom they agree or disagree with |
| **Graph** | who says what, and who agrees or disagrees, one or two steps around a card, a person, a term or a text; the same as a list for the keyboard |
| **Sources** | each site with a warning: on or off, its login and when that ends, its steps; what an agent has read there; what waits to be explored |
| **Review** | the questions that wait for you: whom a text means, two cards that say the opposite, and cards of a [sample](improving.md#the-sample) to check; what you have settled |
| **Improvement** | how many of the checked cards were right, by month and [version](skills.md#versions-what-a-session-follows); your minutes; sites that must be learned again and paused sources; the tests of changed versions. Before the first card is checked it says that there is nothing to measure yet ([Are the cards right?](improving.md)) |

<img src="assets/dashboard-card.png" alt="A card of the invented store: the claim, three quotes, and the support of 66 with everybody who counts for or against it" width="80%" />

- **Search** finds by keyword at once, and by meaning as well when the [helper process](cli.md#the-helper-process) runs. Words are matched as typed: use English ([Search → Languages](search.md#languages)). Each hit says why it is there. The address holds the words and the filters.
- **Support** is the number of [Support](support.md). With more than 4,000 cards the overview works out its columns from 2,000 of them, spread over the whole store, and says so. The number of one card is always exact.
- **Graph** leaves out the sources that a person owns. [`fsh graph`](graph.md) shows them, too.
- **Sources** turns nothing on and takes no login: it shows the command, and you type it ([Sessions](sessions.md)).

## Answering in Review

The page asks as [`fsh persons review`](persons.md#the-review-list) does. It says that an agent has proposed something, but not what. You see that when your answer is another one, or when you press "Show it now".

1. **Press your answers.** They wait on a list in this browser, up to 20 of them. "Take it back" removes one.
2. **Copy the command** that stands there and paste it into a terminal of your own:

   ```bash
   fsh persons review --answers '12.31af580e307d=same:ada-example/34 13.d8d19246a395=new/9'
   ```

3. **Read the list in the terminal.** It says each answer in words, from the store as it is now. Then type `people`. A word that was pasted along with the command does not count.
4. **Go back to the page.** It reads the questions again and finds your answers under "Settled".

An answer counts only for the question as you saw it. `31af580e307d` is the mark of that question. When a text or a candidate has come since then, the terminal stores nothing for it, and the page asks again and says why. The number behind `/` is the seconds that you took, at most 300; it is left out after "Show it now".

- **Two cards that say the opposite:** each answer has a command of its own, `fsh review decide … --type contradiction`, with your reason in it.
- **Cards to check:** press "Right", "Cannot be told", or "Wrong" and one of four reasons. They have a list and a command of their own, `fsh review decide --type sample --answers '…'`, also up to 20, and the word is `cards`. When none waits, the page says when the next ones are drawn. It never says what has made a card, nor what an agent has said of it ([why](improving.md#the-sample)).
- **Taking back what is stored** is a command, too: `fsh review decide 12 --as reopen --reason='…'`. The question then waits for an agent first. An answer about a card is not taken back; another one takes its place: `fsh review list --type sample --status settled` shows your answers with their marks.
- **The list belongs to this browser and this home folder.** It stays when the page or the server is closed. Another browser does not know it.
- **Started by an agent program, Review has no buttons.** Without the hidden words nobody can judge.

## Who sees what

The page shows what the one who has started it may see. You see everything in a terminal of your own. Started by an agent program, the page says so and shows what that program sees: the words of stored texts stay hidden ([Sessions](sessions.md#an-agent-reads-for-you)). This is found out once, at the start, and nothing in the page can change it.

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
| "has changed since your answer" in Review | the question got another text or candidate: look at it again and answer |
| "none of these answers can be stored" in the terminal | the same for all of them, or they are settled: go back to the page |
| `CONFLICT`, the port cannot be used | another one runs already, or `--port 9879` |
| "The helper process is not running" | nothing is missing; answers take about a second longer, and the search finds keywords only |

Design and rules: [`specs/15-cli-ui-and-web.md`](../specs/15-cli-ui-and-web.md). The page itself is in [`web/`](../web/README.md); `make web-build` builds it again after a change.
