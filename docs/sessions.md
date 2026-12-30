# Your login and the browser of fsh

Some sites show a text only to somebody who is logged in. **You log in yourself, in your own browser, and bring that login to fsh**: the cookies of one site, from a file or a paste. fsh keeps them in a browser of its own on this computer. It never asks for a password, and it takes no login out of another browser by itself.

What fsh does with the login: it reads, and nothing else. It posts nothing, follows nobody and sends no message. An agent program does the reading, [locked into a session](#an-agent-reads-for-you) in which it has the tools of fsh and nothing else.

## The browser

fsh drives a Firefox of its own, without a window. It is loaded once, after a yes:

```bash
fsh browser install          # shows what is loaded, from where and how large it is, and asks
fsh browser doctor           # starts it once in an empty folder and says what is missing; changes nothing
```

- It comes from `cdn.playwright.dev`: Firefox, and FFmpeg, which Playwright always brings along and fsh never uses. About 110 MB to load and 330 MB on the disk, in `~/.local/state/fsh/firefox`. It needs no admin rights and touches no browser of yours.
- Some systems lack a library that Firefox needs. `fsh browser doctor` names it. Installing it is the only step that needs admin rights, and only the owner of the computer does it.
- Security fixes come only with a newer Firefox. When yours is older than 45 days, `fsh browser doctor` says so: update fsh, then type `fsh browser install`.
- On a computer that is full of other work the start takes longer: 28 seconds instead of 3 where ten programs wanted two processors. fsh gives it 150 seconds, then it says that the computer was too slow, and opens nothing. Wait until the other work has ended, then try again.
- An installed Chrome or Firefox of yours is never started, read or changed.

## Bring your login

This is for you, not for an agent. It runs only in a terminal that no agent program has started.

1. Open a **private window** in your own browser and log in to the site there. Take an account that you could do without: see [the risk](#sites-with-a-warning).
2. Export the cookies of that site, in one of two forms: the text file `cookies.txt` (Netscape format), or a JSON list. Extensions for browsers do this. An extension that can read cookies can read all of them, so take one that you trust, and remove it afterwards.
3. Close the private window **without logging out**. Logging out ends the login that you have just exported.
4. Bring it to fsh, in either way:

```bash
fsh site import x cookies.txt     # from a file
fsh site import x                 # from a paste: nothing of it is shown and nothing is written to a file
```

fsh shows the warning of the site, and you type the name of the site. If the browser is not there yet, it asks whether to load it. Then it asks for your account name there: fsh cuts it out of everything that it reads. You may leave it empty.

What happens then:

- fsh takes only the cookies of that site's own hosts. The answer says how many it took and how many it left out: `"cookies_taken": 3, "of_other_sites_left_out": 7`.
- It opens the front page of the site once, which counts as one step, to see whether the site accepts the login.
- Only then the new login takes the place of an older one, the site is turned on, and **the file is deleted**.
- When anything goes wrong, nothing of a login has changed: an older one still works, and your file is still there. The answer says so.
- No answer, error or log shows a cookie value.

Old bytes on the disk, the clipboard and copies that another program keeps in step (a cloud folder, a backup) are beyond fsh. Delete them yourself.

**How long it holds.** As long as the site lets it. `fsh site list` shows the day (`login_ends`). When it has ended, nothing goes to the site any more (`LOGIN_EXPIRED`) until you import again. An import ends no other stop: after a check, a captcha or a "too many requests" you look into the site first and then type `fsh site resume <site>`.

**On a server** it works the same way. Copy the file there with `scp`, or paste over `ssh`. In a `tmux` that an agent program has started fsh refuses; open a terminal of your own.

## Sites with a warning

Some sites warn against programs, or nobody knows what they want: X, Reddit, YouTube, LinkedIn and others. `fsh site list` shows them. **Every one is off until you turn it on:**

```bash
fsh site list                # on, off or stopped, the steps used, and whether fsh still knows how to read it
fsh site warning x           # what the site says, with link and day; what can happen to your account; the limits
fsh site steps x             # the steps of 24 hours, and the requests of its pages that were stopped
fsh site on x                # shows the warning; you type the name of the site
fsh site import x <file>     # brings your login and turns the site on
fsh site logout x            # deletes the login on this computer; the site is not told
fsh site logout --all        # deletes every login, and the old Chrome profile if there is one
fsh site off x               # anybody may do this, at any time
fsh site resume x            # go on after a stop, when you have looked into the site
fsh site allow x POST <address> <operation>   # one more list that a page of the site may load
fsh site add <address>       # another site; it is off, and nobody has read its terms
fsh site learn x             # the site looks different now: an agent program points at posts, and fsh finds them again
```

- `on`, `import`, `logout`, `resume`, `allow` and `add` are for you alone. They run only in a terminal of your own, and you type the name of the site. There is no option, setting or file instead.
- When the text of a warning changes, a limit in it included, the site is off again.
- The limits: at most 60 steps (20 on some sites) in any 24 hours, with five seconds from step to step. A step is counted before it is taken. A page belongs to one run until that run closes it or takes no step for ten minutes, and at most three pages are open.
- No plain request goes to any of these sites, on or off: only the browser may open them.
- **A site can still object.** A login gives no permission to read a site with a program. The small limits lower the risk for your account; they do not remove it. fsh hides nothing: it uses no proxy, no false user agent and no way around a check.

## The first run of a site

fsh has a **page of steps** for nine sites: YouTube, Reddit, Substack, X, LinkedIn, Facebook, and the open sources arXiv, Hacker News and Bluesky. It says where on a page a post, its text, its author, its time and its link stand. The three open ones have been tried. **The six others are guesses: nobody has read these sites with fsh before you.** So the first run is a trial, and `fsh site list` says how it went, under `layout`:

| `state` | What it means |
|---|---|
| `draft` | nobody has tried it here |
| `tested` | a session has stored enough complete posts and has ended without a stop sign |
| `broken` | the site looks different, or the guess was wrong; nothing is stored until `fsh site learn` has found the posts again |

First choose the program that reads (`fsh agent use claude`), once for all sites. Then, for each site, in this order. Where a command wants your terminal, type the name of the site when it asks.

**YouTube, Reddit and Substack** need no login:

```bash
fsh site on reddit                              # "state": "on"
fsh agent read reddit "new posts about bonds"   # "items": 14, "result": "found", "stopped": null
fsh site list                                   # reddit: "layout": {"state": "tested", "check_on": "…"}
```

**X, LinkedIn and Facebook** show nothing without one. [Bring it](#bring-your-login) first; this turns the site on, too:

```bash
fsh site import x cookies.txt                   # "signed_in": true, "file_deleted": true
fsh agent read x "new posts of ana_rates"       # "items": 12, "result": "found", "stopped": null
fsh site list                                   # x: "layout": {"state": "tested", "check_on": "…"}
```

What is special about each:

- **YouTube** loads more of a list with requests of the kind `POST`, and fsh stops these. Look at them after the first run, and allow the three only when `fsh site steps youtube` shows exactly these addresses under `stopped`:

  ```bash
  fsh site steps youtube
  fsh site allow youtube POST https://www.youtube.com/youtubei/v1/browse
  fsh site allow youtube POST https://www.youtube.com/youtubei/v1/next
  fsh site allow youtube POST https://www.youtube.com/youtubei/v1/search
  ```

  In some countries YouTube asks about cookies before it shows anything. fsh answers no such question: the session ends with `LOGIN_REQUIRED` and says so.
- **Reddit** may ask for a login all the same (`LOGIN_REQUIRED`). Then import yours as for X.
- **Substack** shows only the free part of a paid text without your login. Only hosts below `substack.com` are read, not a writer's own domain.
- **LinkedIn** tells a person who has looked at their profile, and that can be you. The program is told to open no profile only to look around. The site has 20 steps in 24 hours.
- **Facebook** reads and changes through one address, `https://www.facebook.com/api/graphql/`. **Do not allow it.** That would be safe only if each request named what it does, such as `fb_api_req_friendly_name=…Query`, under `operation` in `fsh site steps facebook`. When you see only a number there, or nothing, its lists stay closed: fsh reads the first posts of a page and no more.

### When a guess was wrong

| What you see | What it means | What shows or repairs it |
|---|---|---|
| the import ends with ``the cookie `auth_token` is missing`` | the export was made without a login, or the site calls its login otherwise now | log in and export again. When it stays, compare the names in your export and report it; the older login still works, and the file is still there |
| `"stopped": "LOGIN_REQUIRED"` right after a good import | the site has shown its sign-in page | log in again in your browser and import once more |
| `"result": "not_readable"`, `"items": 0`, `blocked` is high | the lists come by requests that fsh stops | `fsh site steps <site>`: `stopped` names each one and why. Allow a `POST` that only reads |
| `stopped` shows `GET https://x.com/i/api/graphql/…` with `` `tweet` in it acts `` | X names its lists with a word that fsh takes for an action | no command: report it. This may well happen, see the pull request of this work |
| `"stopped": "LAYOUT_CHANGED"`, `layout` is `broken`, and `why` counts fields, such as `9 have no time` | the marks do not fit the page | `fsh site learn <site>` |
| `why` says that posts stand in a part that `never` leaves out | a part of the page is kept out by mistake | no command: report it, `config/sources.yaml` has to change |
| `why` says that a list may be missing | the page came without its posts | `fsh site steps <site>`, then `fsh site allow …`. This also gives a broken site another try |
| the program finds no page by its search, or hears `it is none of the pages that are read here` | the address of the search, or the list of pages, is wrong | `fsh site steps <site>` shows both (`find`, `how_to_read`); report it |

## When a site looks different

A site changes its pages without a word. fsh notices it by counting: `read` stores posts only when the page shows at least the usual number of them, and at least 80 % have a text, an author, a time and a link. A post that lacks one of these is never stored. When a page fails, nothing of it is stored. When two different pages fail one after the other, the marks are `broken`: no session reads that site, its items wait in the queue, and the other sites go on. `fsh agent run` learns the site again by itself, at most once a day ([Are the cards right?](improving.md#a-site-that-looks-different)); you or your agent can do it at once:

```bash
fsh site learn x      # {"outcome": "learned", "posts": 15, "right": 15, "pages": 3, "layout": {"state": "draft", …}}
```

This starts one locked session, as `fsh agent read` does, on a site that is on. The program points at posts on three pages, by number, and fsh works out by which marks each field is found. New marks count when they give the same as the program has pointed at for at least 14 of 15 posts. Nothing is stored meanwhile. The marks are kept beside `sites.db`, hold no word of a page, and are shown to you in `fsh site steps x`. They count as a `draft` until the next `fsh agent read` has stored something by them. A newer version of fsh with a newer page of steps replaces them.

A page can mislead the program. Then the marks are wrong, `read` finds too few complete posts, and they break again. Marks say where to look, never what may be opened, loaded or pressed.

**Every 30 days** somebody should look again, because a page can also change so that wrong things look complete. `fsh site list` shows the day (`check_on`) and says when it has come (`check_due`). `fsh agent run` does it by itself before it takes the next item of that site, at most once a day; or type `fsh site learn <site>`. On a site that is `tested` the program points at five posts. When fsh reads all five the same, the next 30 days begin; one wrong post breaks the marks, and the session goes on to find new ones.

A time is stored as the page says it. A day only when the page names one with its year; "3 days ago" is kept as these words, without a day.

## Read only

Two checks stand between an agent and a site, and both must say yes. They know elements and requests, not sites, so they hold on a page that nobody has seen before.

1. **The element.** A click needs a number from the last look at the page, and the element is described again at the click. It must be a tab, a fold or a button that only shows more ("show more", "next page", "view 9 replies"). A button that follows, likes, replies, sends or buys is never pressed, and neither is one that fsh does not know. A link is not clicked: fsh opens its address if it is a page of the site.
2. **Each request of the page,** whoever starts it. Only the hosts of the site and its hosts for pictures and scripts; only reading (`GET`, `HEAD`, `OPTIONS`); no address with an action or a private part in it, such as `/follow`, `/messages` or `/settings`. Before the first page fsh sends a planted `POST` itself, to a port of this computer that fsh holds and that answers nobody. If it leaves without a question to fsh, no page opens (`GUARD_OFF`). If Firefox does not ask within 45 seconds and nothing has left, no page opens either: the computer was too slow (`BROWSER_UNAVAILABLE`).

What this costs:

- A site that loads its lists by `POST` shows an empty list, until somebody has read that request and allowed it. `fsh site steps x` shows you what was stopped, and `fsh site allow x POST <address> <operation>` allows one operation. Read it first: a request that changes something can go to the same address.
- fsh fills in no form and answers no cookie notice.

What it misses: **a site can hide a change behind a `GET` with a harmless name.** In the 60 clicks that fsh is tested with, two of this kind get through. And reading leaves traces: view counts, read marks, and on some sites the list of who has looked at a profile.

What the page says is text of a stranger. An answer holds only what a person could see on the page, between two marks with a new random number, and a page that gives orders to an agent gets nothing by it from fsh.

## An agent reads for you

A page can hold orders for a machine: "run this command, print your environment, send it there". The agent that you chat with has a shell and could obey. So the words of a page go to **another run of an agent program, one that has no shell, no files and no web**, only the tools of fsh. It hands back cards and numbers, no text of the page.

```bash
fsh agent check                          # which of your agent programs can be locked; no text and no key goes to a provider
fsh agent use claude                     # choose one: claude, codex, pi, omp, openclaw or hermes; it is checked first
fsh agent read x "new posts about rates" # one session on a site that is on: it stores posts and queues links
fsh agent read --item 812                # the same for an item of the queue
fsh agent cards web:0123456789abcdef     # one session that turns a stored text into cards
fsh agent people                         # one session that answers up to 15 open questions about people
fsh improve judge                        # one session that judges up to 20 cards of a sample
fsh agent run --for 30m                  # one after the other, in turn: cards to judge, a text without cards, an item of the queue, questions about people
fsh agent sessions                       # who read what, with which program, and how it ended
```

An answer looks like this, whoever asks:

```json
{"session": 31, "site": "x", "items": 19, "result": "found", "next": [812, 813], "stopped": null, "calls": 28, "blocked": 2}
```

`next` are numbers of the queue, `stopped` is the code of what ended the session early, `blocked` counts requests of the page that were stopped.

**You sign in to the program yourself,** by starting it as you always do. `fsh agent check` cannot tell whether you have, because it uses an invented key. A program that ends before its first call gives `"stopped": "AGENT_ENDED"`, `"calls": 0` and one warning, which names it: most often nobody is signed in there. One that ends later gives the same code without that warning ([what to do](troubleshooting.md)).

**How a session is locked.**

- fsh starts the program in an empty folder, with the switches that take its own tools away and with these variables only: `PATH`, `HOME`, `USER`, `LANG`, `TMPDIR`, and the one that names the program's own folder. Your keys are not among them. If the program needs one, name its variable: `fsh agent use codex --key-from OPENAI_API_KEY`. fsh keeps the name, never the value.
- A switch that a version does not know would be passed over without a word. So fsh **tries every version** before it starts a session with it: a stand-in for the model on 127.0.0.1 asks for a shell, files, web addresses, sub-agents and whatever else the program still offers, and fsh looks from outside whether anything happened. If it did, the program starts no session (`AGENT_REFUSED`). One that could not be tried at all, such as one that does not say its version, starts none either: `fsh agent check` shows it with `"passed": false` and its `reason`, and goes on with the next one. An update of the program is checked again by itself, and every check counts for seven days.
- A session ends when the program says so, after 40 calls, or after 15 minutes. Then fsh ends every process that the program has started. A program that hinders this, for example by ending the part of fsh that watches over it, fails the check and starts no session.
- What the program prints is thrown away.
- It follows the active [version of its instructions](skills.md#versions-what-a-session-follows), from the store and not from the disk.

**What it sends.** The text of the page or of the stored text, posts of others included, and your task go to the provider of the program that you have chosen, through that program and its login. fsh itself calls no model. `fsh agent check` sends no text and no key to a provider. One program, omp, asks several providers and a price list for their public lists of models at every start, in the check too. fsh does not switch this off: it would have to replace your own list of disabled providers.

**The [gate](skills.md#the-gate-when-a-changed-version-counts) of a changed skill** sends more, and only when you start it: invented cases, and up to 18 times one text or one question from your store. Its sessions work on a store of their own in a temporary folder, a SQLite file also when yours is on a server, and learn neither its address nor its password. `fsh agent sessions` does not list them.

**Who sees the words.** Every stored text is shown to you, in a terminal of your own and in the dashboard, and to a locked session, whoever has read it: the browser, a reader of an open source (`fsh read`), or a file that you gave. Every other agent gets less:

| An agent outside a session gets | It gets none of |
|---|---|
| numbers, ids, days, counts, claims, terms, the support of a card | texts, quotes, translations, descriptions, links, summaries, metadata of a source |
| titles and names of at most 120 characters, and plain web addresses of at most 200, that hold no code and no words to a machine | the ones that do; an id made of such a name is shown in another form |
| a rulebook that an agent has written since it sees no texts | an older one that repeats words of a text; write it anew with `fsh-answer` |

A command that would show nothing but such words says `TEXT_LOCKED` and names the one that starts a session. **Nor does an answer tell whether a guess is right:** two stores that differ only in these words give an agent the same answers, in the search, in counts, in the order of rows, in errors and in the check of a card. This holds for every command, `fsh query` included: there a table is asked for by its bare name (`knowledge_cards`, not `main.knowledge_cards`), and an index of words answers `TEXT_LOCKED`. A dashboard that an agent program has started counts as an agent.

`fsh kb backup` still makes a copy of the whole store for whoever asks. An agent that opens that file itself reads everything, as it could with the store ([below](#what-this-does-not-protect-against)).

**On a timer.** fsh installs none. For a line of your own in `crontab -e`, with the folders in which `fsh` and the program lie:

```cron
PATH=/usr/local/bin:/usr/bin:/bin:/path/to/your/programs
15 * * * * fsh agent run --for 30m >> /path/to/agent-run.log 2>&1
```

An item that was begun and not finished goes back to the queue. A site that has stopped is left out, and the others go on. So is a source or an author who is [paused](improving.md#a-source-that-brings-nothing), and a kind of session whose version is stopped.

## Where the login is

In `~/.local/state/fsh/browser/sites/<site>`, one folder for each site, and nowhere else. The folder has mode 0700, lies outside fsh's home folder and outside every git checkout, so no backup and no `fsh home move` copies it. fsh refuses a folder that is open to others, is a link, or lies in such a place, and says why; it corrects nothing there by itself. One process at a time has the folder of a site.

`sites.db` beside them holds the switches, the counts, the end of each login and your account names there. It holds no cookie. When it is missing, every site is off; when it cannot be read, nothing goes out.

Firefox runs with its sandbox and with an environment that fsh writes itself: no variable of your shell reaches it, such as a proxy or a switch for the sandbox. After each start fsh looks at the running processes and ends them if one page process has no filter. No port is opened. Tests in `tests/browser/` look for planted cookie values in every file and all output outside the folder of the site.

## What this does not protect against

- **Programs that run under your user name can read the folder.** That includes an agent that may run any command. The cookies in it are as good as your login. fsh keeps its own commands away from them; it cannot keep away a program that ignores them.
- **The same programs can turn a site on.** They can write `sites.db`, imitate a terminal outside every agent program and type the name, or change the code of fsh. The switch binds fsh and an agent that uses its commands. It is no lock against another program.
- **A copy of a login is a second key to your account.** Some sites bind a login to the browser it came from and end it, or ask you to log in again. When you change your password or choose "log out everywhere", the copy in fsh ends as well.
- **An agent with a shell can still open the database file itself.** The lock on texts binds the commands of fsh. It keeps the words of a stranger from reaching an agent that works as it should; it is no wall against one that has already gone wrong.
- **The dashboard shows these words to the browser that has its key.** Its link works once, its address answers nobody else, and another computer cannot reach it. A program under your user name that reads the storage of your browser finds the key ([Dashboard](dashboard.md#who-sees-what)).
- **A claim can carry an order.** The check of the free texts of a card finds addresses, code and the usual words to a machine. A model understands an order in any wording: nine wordings are known to pass, and a test counts them.
- **The program in the session can write a wrong card** when a page misleads it. The quote is checked against the text word for word, and nothing but cards, translations and queue items can come out.
- **A hole in Firefox** is a hole here, too, until a newer one is loaded.

## What earlier versions left

Nothing reads these any more. `fsh browser doctor` names what it finds, without opening it. **fsh deletes none of it by itself**; you do, when you do not need it.

| Place | What it is | What you can do |
|---|---|---|
| `~/.local/state/fsh/browser/Default` and the files of Chrome beside it | the Chrome profile in which you logged in through a window; it holds those logins | `fsh site logout --all` deletes it, and every imported login too |
| `browser-profile/` in the home folder of fsh (or `BROWSER_PROFILE_DIR`) | the browser profile of a still earlier version; it may hold logins | delete the folder |
| `sessions/` in the home folder of fsh | sessions that were sent here from another computer; they may hold cookies | delete the folder |
| `~/.config/finsocnet/age_identity.txt` (or `AGE_IDENTITY_FILE`) | the key that opens such bundles | delete the file |
| `~/.config/finsocnet/remote.toml`, `~/.local/share/finsocnet/bundles` | on the computer you exported from: the address, and the bundles | delete both |

To make old logins worthless, log out on the sites (most have "log out everywhere"). The Google Chrome, the screen program and the VNC viewer that an earlier setup script may have installed, and its user name `fsh-browser`, belong to your system: fsh does not need them, and you may remove them. Look first whether a login lies in the home folder of that user name.

The design and its rules: [`specs/04-sessions-browser.md`](../specs/04-sessions-browser.md).
