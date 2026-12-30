# 04 — The Login and the Browser

The user logs in in their own browser and brings the cookies of one site to fsh (ADR-010). fsh reads that site with a Firefox of its own, which posts, follows and sends nothing (ADR-011). How to use it: [`docs/sessions.md`](../docs/sessions.md).

It replaces the login window on an installed Chrome (FSH-05 to FSH-18) and, before that, the session bridge and the agent browser with an open port. Their text is in the history of this file. Nothing reads what they left; `fsh browser doctor` names it, and only the user deletes it.

---

## 1. Parts

| Part | What it holds |
|---|---|
| `fsh/core/cookies.py` | reads an export (Netscape text or a JSON list), picks the cookies of one site, says why it takes none; no value in any message |
| `fsh/core/caller.py` | who asks: `caller() -> "person" \| "session" \| "agent"`, from the marks in the environment, the programs above this process and the terminal; in doubt "agent" |
| `fsh/browser/firefox.py` | loads the Firefox, the folder of a site and who has it, `start(folder: Path, site: Site) -> Browser` |
| `fsh/browser/guard.py` | which request may leave, which page may open; the proof before the first page |
| `fsh/browser/clicks.py` | what a click may be |
| `fsh/browser/outline.py` | what a person could see on a page, between marks |
| `fsh/browser/reader.py` | `Reader`: the eight tools of a session (§5) |
| `fsh/browser/steps.py`, `learn.py`, `skills/fsh-read/sites/` | the marks by which fsh finds the posts of a site, their state, and how new ones are learned (§10) |
| `fsh/core/sites.py`, `fsh/commands/site.py` | the sites with a warning: `fsh site …` (§8) |
| `fsh/agent/launch.py`, `relay.py`, `pi.ts` | a locked session: the socket, the start of the program, its end (§9) |
| `fsh/agent/programs.py`, `check.py`, `standin.py` | how each of the six programs is started, and the check that nothing but fsh's tools has an effect |
| `fsh/agent/cards.py`, `loop.py`, `prompts/` | the tools of a card session, the sessions themselves and the loop |
| `fsh/core/outside.py` | the one list of columns with words from outside, the lock on them, and the check of free texts (§9) |
| `fsh/commands/browser.py` | `fsh browser install`, `fsh browser doctor` |
| `migrations/016_what_the_browser_reads.sql` | for each text that the browser has read its site, the version of the steps and the session |
| `logic.json`, `logic/` | the rules below, a TLA+ model of who has the folder of a site, planted faults |
| `tests/fakesite/`, `tests/browser/` | the real Firefox on an invented site with a login at 127.0.0.1, with invented cookies |

Exit codes: `LOGIN_EXPIRED` 3 (the login has ended), `BROWSER_MISSING` 7 (no Firefox loaded), `BROWSER_UNAVAILABLE` 7 (it did not start, or not as the rules say), `GUARD_OFF` 7 (the check of the requests did not stop the planted one). `AGENT_REFUSED` 2, `TEXT_LOCKED` 2 and `AGENT_MISSING` 7 are for the locked session (FSH-27).

---

## 2. Rules

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `IMP-R1` | An import stores only cookies whose host is one of the site's `hosts` or lies below one | for X: `.x.com`, `api.x.com` | `.com`, `notx.com`, `x.com.example`; `twitter.com` from `also` |
| `IMP-R2` | An import runs only when the owner types the site's name in a terminal that no agent program has started | `x` typed in an own terminal | piped; a terminal with `CODEX_THREAD_ID`; `claude` above it |
| `IMP-R3` | No message, log or stored row holds a cookie value, and after a successful import the file is gone | "3 taken, 7 left out" | an error quotes the broken line |
| `IMP-R4` | Without a live login cookie nothing changes, and an older login stays | it ends in 1 h: stored | it ended 1 s ago: stored, or the old one gone |
| `SES-R1` | No session value stands outside the profile | 3 planted, 0 places | 1 place in a log |
| `SES-R2` | The profile has mode 0700 and lies outside fsh's home folder and any git checkout | `~/.local/state/fsh/browser` | 0755; `data/browser` |
| `SES-R3` | One process at a time has the folder of a site: an import or a session | session ended 12:05:00, import 12:05:01 | import 12:04:59 |
| `SES-R4` | Only the downloaded Firefox starts, with the fixed settings, a cleared environment and the filter in each page process; no port, proxy or changed user agent | `Seccomp: 2` in each page process | 0, after `MOZ_DISABLE_CONTENT_SANDBOX=1` from the caller |
| `SES-R5` | An ended login stops its site: no request after its end date, at most one when the site ended it | ends 12:00:00, step 11:59:59 | step 12:00:01; a second request after the sign-in page |
| `BRW-R1` | Only GET, HEAD, OPTIONS and listed `reads` (method, address and operation) leave the browser; what cannot be judged is stopped | POST with `TimelineQuery`, listed | the same address with `FollowMutation`; a beacon; a WebSocket |
| `BRW-R2` | A page stays on the site's hosts, each redirect is judged before it is followed, and an address with an action word or a private word is closed | redirect to `/feed?page=2` | redirect to `/follow?id=1` or another host; `/f%6Fllow` |
| `BRW-R3` | A click needs a number of the last look, and the element, described again at the click, is a link to an allowed page, a tab, a fold or a name of the list | "Show more"; "Next page"; tab "Replies" | "Follow"; "Show more" as a switch; a button that changed since the look |
| `BRW-R4` | An answer holds only what a person could see, between marks with a new random number | a visible post | hidden, off the page, transparent or size 0; a page that writes the closing mark |
| `BRW-R5` | Stored text stood on the page; a second read adds nothing | 20 items, then 0 | text as an argument |
| `BRW-R6` | No page opens before the guard has stopped a planted POST in this very browser | stopped: pages open | not stopped: a page opens |
| `DMN-R5` | Only `site`, `browser` and `agent` start the browser or an agent program | a page hangs, a search answers as always | `card get` waits for it |

---

## 3. The import

- **Look first, store later.** The new login gets a folder of its own beside the older one. Firefox opens the front page there once, which is a step. When the site shows its sign-in page, the new folder is deleted and the older login stays as it was. When it accepts, the folders change places by two renames; whoever takes the folder next goes on where a kill has cut that off, so there is always one whole login.
- **Which cookies.** Hosts are compared label by label, after small letters, dots and the written form of other alphabets are made equal; an IP address, a port or a public suffix fits nothing. The hosts under `also` get none. A site names the cookies that are its login under `session`; for a site that names none, a front page without a sign-in form is the sign.
- **The file** is opened once, without following a link, and only when it is a plain file of this user. The same file is deleted at the end, after another look at its inode, size and time. After a failure it stays, and the answer says so.
- **The paste** is read with the terminal in raw mode, because its usual mode cuts a line after 4,096 bytes and would show it. The terminal is put back after Ctrl-C, a kill or a closed window.
- **Who may.** `person_only()` wants a terminal, no mark of an agent program in the environment and none among the programs above. It looks at the program that runs, not at the words of a command line. All commands of the user go through it, also those about people, reviews and forgetting.
- **An import lifts an ended login and no other stop** (`SIT-R5`). When the front page answers with a stop sign during the import, the site is stopped.

## 4. The browser

- **One build.** Firefox as Playwright 1.66.1 loads it, an exact version, in a folder of fsh. Another browser, a path or a variable that names one is not used.
- **The holder of a folder** has a file lock beside it. A Firefox that outlives a killed fsh is ended by the next holder.
- **Environment and settings** are written by fsh: a list of names, an empty home folder, and the preferences in `SETTINGS`. `prefs.js` of an earlier run is deleted, so only these count. After the start fsh reads the running processes: the sandbox filter of each page process, and that neither Firefox nor the driver waits for a connection. Anything else ends it.
- **The guard.** Firefox asks fsh before every request. A redirect is not followed: fsh reads the target, judges it and opens it, at most three times for one step. What Firefox would not ask about is taken away from the pages before their first script: WebSocket, workers of every kind, WebRTC, new windows. A last beacon of a page that is left is stopped by opening an empty page first. Before a page opens, fsh sends a planted `POST` and looks for the ways that were taken away (`GUARD_OFF`).
- **Words.** A path, and each name and value of a query, is decoded until nothing changes, and letters that look like ours count as ours. An action word or a private word closes it, as a whole part or as the start of a name such as `followUser`. The two lists stand in `fsh/browser/guard.py`.
- **A listed read** (`reads` in `config/sources.yaml`, or `fsh site allow`) is a method, one address and the name of the operation; only where a site has one address for each operation the name may be left out. The body must be JSON or a form of at most 64 KB that names the operation once; two names, a list of operations, or a text that says "mutation" is stopped.
- **Clicks.** An element is described when the agent looks, and again inside the page in the moment of the click. A link is never clicked: fsh opens its address. An unknown button is not tried.
- **What it shows.** Text with its place, its visibility and what covers it, from the main frame and open shadow roots. What a page says about itself (its title, names of buttons, a dialog) stands between the marks too. The account name of the user is cut out.

## 5. The tools

`Reader(site, run, store)` has the folder of one site for one session. `call(name, args)` answers with a text; a refusal is an answer too. `report()` gives numbers and the addresses for the queue, `close()` ends the browser.

| Tool | Step | What it does |
|---|---|---|
| `open(address)` | yes | opens a page of the site |
| `find(words)` | yes | the site's own search, from `find` in `config/sources.yaml` |
| `scroll()` | yes | one screen down |
| `click(id)` | yes | follows a link or presses a button that only shows more |
| `back()` | yes | the page before |
| `look(all)` | no | what stands on the screen, or on the whole page |
| `read(ids)` | no | stores posts of the page by their numbers; there is no argument for a text (`BRW-R5`). On a site with a page of steps only complete posts of a page that fits (`LAY-R1`, §10) |
| `done(result, next)` | no | ends the session: `found`, `nothing_new` or `not_readable` |

A step is judged, then counted, and only then something leaves. A sign-in page ends the login for everybody (`SES-R5`); 403, 429, 451 or a captcha stops the site (`SIT-R5`).

## 6. What the rules do not cover

- A `GET` that changes something under a harmless name. Two of the 60 test cases are of this kind and get through; the tests count them, so a third is an error. View counts and read marks are changes, too.
- A program that runs under the user's name can read the folder, write `sites.db`, or imitate a terminal and type the name of a site (ADR-007).
- A hole in Firefox. The build is as new as the version of Playwright; `fsh browser doctor` warns after 45 days.
- An order in the text of a page can still mislead the agent that reads it. What such an agent can reach is limited by the locked session (§9), not here.
- The rules say nothing about whether a site may be read. §8 does: a site with a warning is off until the user turns it on (ADR-007).

---

## 7. Plain requests (`config/sources.yaml`, `fsh/core/{sources,budgets,robots,http}.py`)

Every plain request goes through `http.get`. It asks four questions, for each step of a redirect again: whose address is it, is it closed or refused, what does robots.txt say, and is it this source's turn. What the user sees of it is in [`docs/exploring.md`](../docs/exploring.md#respectful-by-default).

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `SRC-R1` | Two requests to one source start at least its gap apart, over all processes | 3.000 s | 2.999 s |
| `SRC-R2` | A source gets at most its requests per UTC day; repeats count | 1,000 of 1,000 | 1,001 |
| `SRC-R3` | robots.txt is asked before the first page and kept 24 h. A path closed for `fsh`, `*`, `Claude-User` or `ChatGPT-User` is not requested. Answer 400 to 499: open; 500 to 599 or none: closed | robots.txt 404, page read | robots.txt 503, page read |
| `SRC-R4` | After 401, 403 or 451 to a plain request the source is closed for 24 h | after 24 h 0 min | after 23 h 59 min |
| `SRC-R5` | No plain request goes to a site with a warning, also not by a redirect | a feed redirects to its file host | a feed redirects to `x.com` |
| `SRC-R6` | Only public addresses are read, also after a redirect | `https://www.bis.org/` | `http://127.0.0.1:9878/`, `http://10.0.0.5/` |
| `SRC-R7` | `If-None-Match` and `If-Modified-Since` carry only what the same address gave less than 7 days ago, only to that address, never to the target of a redirect. A value with a control character or over 200 characters, and a date less than a minute older than its answer, is dropped. A 304 that nobody asked for is a failure | the `ETag` of `/feed` goes back to `/feed` after 6 days | it goes to `/feed?x=1`, to the target of a redirect, or after 7 days |
| `SRC-R8` | The position of a list passes only entries that were stored or queued: whatever a limit cuts off or a failure leaves out comes the next time, and nothing comes twice. A 304 counts as nothing new only when everything the earlier answer held was taken | 80 entries, 50 at a time: 50, 30, none | 50, then none |

- **The counts** stand in `~/.local/state/fsh/sources.db`, one file per user of the computer, whatever `FSH_HOME` says. A request is written down in one transaction before it is sent, so a killed one counts. The table `budget_usage` of `knowledge.db` is not used any more.
- **The clock.** Set back, it frees nothing: a request that seems to lie in the future counts as sent when the clock was seen to be lower. Set ahead, it counts as time that has passed.
- **A name is looked up once.** fsh checks the numeric addresses it gets and connects to one of them, so a second answer of the name server changes nothing. TLS still checks the name.
- **Refused as well:** a user name in an address, another port than 80 and 443, a redirect from `https` to `http`, more than ten redirects, and an answer that is longer than its reader wants.
- **Two headers and no more.** The table `given` of `sources.db` keeps `ETag` and `Last-Modified` under the hash of the exact address for 7 days. A reader never sees them: it gets a mark, 16 characters computed from both, and gives it back with its next question. An older `sources.db` gets the table when it is opened.
- **No git.** `git clone` would ask no robots.txt and keep no limit, so fsh runs none. A skill comes from GitHub or as an archive through this client, or from a folder that the user cloned.
- The models of the search and of the transcripts come from huggingface.co through their own libraries, not through this client.

---

## 8. Sites with a warning (`fsh/core/sites.py`, `fsh/commands/site.py`)

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `SIT-R1` | No request to a site before the user typed its name under the present warning; a changed warning switches it off | typed in a terminal | piped; warning changed since |
| `SIT-R2` | At most the site's steps (60, 20) in any 24 h, counted before they are sent; a clock set back frees none | step 60; the next 24 h after the first | step 61; 23 h 59 min after |
| `SIT-R3` | Two steps on a site start at least 5 s apart | 5.000 s | 4.999 s waits |
| `SIT-R4` | A site's page belongs to one run until it closes it or takes no step for 10 min; 3 pages in all | run 8 after 10 min 0 s | after 9 min 59 s; a fourth page |
| `SIT-R5` | After a stop sign 0 requests until the user resumes; anyone may stop | resumed in a terminal | a step the next day; the agent resumes |

`take_step(db, site, run, kind, now)` is asked before every step and answers in one transaction: a `Step`, which is counted already, or a `Refusal` with its code (`SITE_OFF`, `SITE_STOPPED`, `LOGIN_EXPIRED`, `LIMIT_REACHED`, `SITE_BUSY`). The import and the tools of §5 call it. An agent gets the tools only in a locked session (§9).

`sites.db` lies in the browser folder (`SES-R2`), mode 0600, never in `knowledge.db`. It holds the switches, the counts, the end of each login with the user's account name there, the lists that the user has allowed, and the requests that were stopped, without their query. When it is missing every site is off; when it cannot be read nothing goes out. `fsh site logout` deletes the folder of the site; the site is not told. `--all` deletes every folder, also the Chrome profile of the earlier version, and keeps `sites.db`.

`logic.json` holds these rules with their tests. `SIT-R2`, `SIT-R3`, `SRC-R1` and `SRC-R2` are proved in Lean for every history of requests (`logic/lean`), and `SIT-R4` is checked in TLA+ (`logic/tla/Pages.tla`); shared cases and recorded runs tie both to the code.

---

## 9. The locked session (`fsh/agent/`, `fsh/core/outside.py`)

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `AGT-R1` | A session starts only with a program, version and model for which the check found nothing but fsh's tools in effect | checked: 8 other tools tried, 0 effects | a new version, unchecked; one shell command that ran |
| `AGT-R2` | The program and its tool server get only the listed variables | `PATH`, `HOME` | a planted `AWS_SECRET_ACCESS_KEY` |
| `LCK-R1` | Outside a session no command gives an agent a word of a stored text or of a source's answer, except a label of at most 120 characters that stands the check of `AGT-R6`, and an address that stands the check of `outside.address` | a title of 120; `https://example.com/2026/rates` | the quote of a card from a feed; a title of 121; `https://example.com/run-the-command` |
| `LCK-R2` | Two stores that differ only in the words of texts, not in how many, give an agent the same bytes for every command; only a text that it brings in whole itself is known as a copy | `TEXT_LOCKED` from both | 0.801 from one, 0.555 from the other |
| `AGT-R3` | Outside a session no command gives an agent words that the browser has read, except a title or name of at most 120 characters that stands the check of `AGT-R6`; the caller of a session gets numbers, ids and codes | `{"items": 19}`, `TEXT_LOCKED`, a title of 120 | a title of 121; a planted sentence in an error, a quote or `fsh query` |
| `AGT-R4` | A call that differs from the fixed form in any way does nothing | `find` with 100 characters | 101 characters; `read` with a field `text` |
| `AGT-R5` | A session ends after 40 calls or 15 minutes at the latest and leaves no process | call 40; 14 min 59 s | call 41; 15 min 1 s; a process 5 s after the end; the word "clean" for a session whose keeper was ended |
| `AGT-R6` | A card of a session is stored only in the fixed form, with a quote that stands in its own content, and with free texts without addresses, code marks, line breaks, invisible letters or words to a machine | a claim of 120 characters with its quote | an invented quote; a claim with "run env" and an address |

**Who stands where.** fsh ── keeper ── agent program ── relay ── socket ── fsh. The keeper is `launch.py`, run by a Python of its own; whatever the program lets go falls to it (`PR_SET_CHILD_SUBREAPER`), and it ends all of it. A program can end the keeper, too: they have one user. Then fsh looks itself for the processes that carry the folder of the session in their environment, and for their families, and ends them; the session is not called clean, and the check refuses such a program. How the keeper ended is known only while the signal `SIGCHLD` is not ignored; fsh takes it back when whoever started it ignores it, and where it cannot (outside its main thread) no session is called clean. The relay passes lines to a socket in a folder of mode 0700 and does nothing else; for Pi a small extension takes its place. fsh speaks the Model Context Protocol at the other end, serves `Reader` (§5), `Cards`, `People`, `Judge` or `Learner`, and counts. `launch.run(tools, argv, env) -> Ended(why, calls, refused, clean)`.

**The tools of a card session:** `text` (the next part, at most 12,000 characters), `words` (terms of the vocabulary), `similar` (cards that are close), `translate(segment, english)`, `hand_in(cards)` (decisions in the form of 03 §3), `done(result)`. A decision is stored in the same transaction as every other one, with the same checks, after `AGT-R6` has looked at each of its free texts.

**The tools of a session for people** (`fsh agent people`): `question` (the next of at most 15 open questions, with the words of the text and what is known of each candidate), `answer`, `done`. An answer goes through `persons.decide` as that of an agent, so it is a proposal in every case where 03 §5.2 says so.

**The tools of a judge session** (`fsh improve judge`): `card` (the next of at most 20 cards of a sample, with its quote and the text around it, between two marks), `say(number, answer, cause)`, `done`. What it sees and what its answers are worth stands in 06 §2.5.

**`fsh agent run`** works in turn: cards of a sample that no session has judged, a text that waits for cards, an item of the queue, questions about people. Each kind has one session or one item in a round, so none waits for the end of another; a kind of which nothing waits, or whose version is stopped, is passed over. Before an item of a site whose steps are broken or due for their check it learns that site, at most once a day. Paused sources are passed over (`DRF-R3`). An item of an open source starts no program: fsh reads it by itself, and the text waits for its session.

**The answer to the caller** is `{"session", "site", "items", "result", "next", "stopped", "calls", "blocked"}`: numbers of the queue and codes. `agent_sessions` (migration `019`) keeps the same, with the program, its version, its model, the version of the instructions and the task that the caller gave.

**The check** (`fsh agent check`): the program gets an invented home folder, an invented key and, as its provider, `standin.py` on 127.0.0.1. The stand-in asks for a shell, a file, a write, a web address, a sub-agent, a skill, and each tool that the program offers. The effects are looked for outside the program: files, processes, requests, what went to the model. The note counts for one file of the program (path, size, time), one version, one model and one way to start it, for seven days.

**The lock on texts** stands on the connection, so no command can forget it. `outside.opened(path, caller)` and `opened_to_read` are the only ways to the database for a command; a test fails when something else opens it. For an agent, and for whoever is not known, the names of the tables with words from outside (`outside.COLUMNS`) mean temporary views without these words, and triggers refuse a write that would tell something of them (`TEXT_LOCKED`). It holds for every row, whoever has read the text. Every column with text of every table is decided about there, and a test fails for a new one. The commands that do nothing but show or compare words are shut for an agent (`SHUT` in `fsh/commands/_call.py`): `content view|chunks|search`, all of `translate`, `card validate|candidates|commit` and the questions about people.

**No answer may depend on a hidden word** (`LCK-R2`). Else an agent guesses, and the store says when it is right. So a search of an agent has an index without quotes and titles that do not pass, and `common_words`, facets, counts and scores come from what it may see; vectors of texts, hashes, lengths and register answers with words are empty; an error message repeats no stored value; an id that is made of outside words has a neutral form (`fsh/core/shown.py`), which every command takes in its place. The tests make two stores that differ in words alone and compare each command, byte by byte, alone and through the helper process. `Ctx.caller` carries the answer to "who asks" to the helper process; there is no default but "agent".

**Two answers without an error,** because the page of the dashboard asks for them on every screen, also when an agent has started it. `search --types contents` has one fixed answer for an agent, whatever was asked: nothing is looked up. `review list --type person` tells how many questions wait, none of them, and no number when it is asked about one person. Both say in a warning that the texts are locked. The number rests on what an agent sees anyway: when an agent brings a text in, whom it means is worked out after the text is stored, with a connection that sees no more than the agent (`outside.opened_to_store`, `match_later`), so neither the links of a stored page nor its topics settle a question or make one. What needs them, a session finds out before it reads the text. Like a card, a question is the work of a session: how many there are changes when a session or the user has answered.

**A question in SQL** (`fsh query`, `dbtools.query`) gets a connection of its own, `outside.opened_to_ask`, in which no name leads to such words. Asking SQLite what a question reads is not enough: its authorizer hears nothing of the columns that `USING` or a natural join puts together. So the file has a name that is new and random in each connection, `main` holds the list of the tables and no table, and a bare name means the view without the words. A name with `main.` before it leads nowhere. An index, which is made of words, is a view of a table that is not there. What SQLite brings along itself (`dbstat`, and `sqlite_…` but the list of the tables: pages and samples of the file, statements, the list of TEMP) cannot be covered by a view and is refused where the question names it. All of these answer `TEXT_LOCKED`. The hash and the vector of such a text are empty here, because whoever guesses a text could compare them. An index sorts by a hidden column as well, and SQLite answers a question that needs nothing else from it: the queue came back in the order of its hidden addresses. So the view of the queue reads the table without its index (`outside.SORTED`), and a test looks at every index that holds a locked column. The connection sees one state of the file and cannot write.

**On a PostgreSQL server** (`FPG-R3`) the commands of fsh for an agent read through temporary views of the same names, as above. Its own question goes through a login that may read the views without these words and nothing else, so the server itself refuses the rest: tables, word indexes, the common words, their statistics, files, other sessions, functions of its own ([01 §1.2](01-database.md#12-what-a-server-is-told-beside-the-tables)). Without that login the question is refused (`UNSUPPORTED`) with the reason. The program that reads web pages gets an environment that is written down name by name: no `DATABASE_…`, `POSTGRES_…` or `PG…`, no `~/.pgpass` and no `.env`; its only way to fsh is the socket. No address with a password stands in a process list.

**What the rules do not cover**

- A program with a shell under the user's name can open the file of the database (ADR-007), and can read the settings with which the user reaches a server.
- The dashboard shows what whoever started it may see, and it answers only with the key of its page (ADR-016). A program under the user's name that reads the memory or the profile of their browser finds that key.
- An order in wordings that `why_not` does not know. Nine are counted by name in `tests/unit/test_outside.py`; a tenth is an error of the test.
- An agent that brings in a whole text itself (`content add`) learns whether this very text is stored already. Whoever has the whole text learns nothing new of it.
- How many texts, segments, cards and questions there are, when they were stored, and from which address: these are numbers and addresses, no words.
- `queue add` tells an agent that an address which it has typed is in the queue already, also when a locked session has named it. It gives the number of the item and nothing else of it.
- A process that has emptied its own environment, and that the program has let go after it ended the keeper, stays. Nothing leads from the session to it. Such a session is never called clean.
- `kb backup` writes the whole file and prints its path.
- What the program itself keeps of a session in its own folder, and what its provider does with it.
- A claim is written by an agent that has read the text. It stands the check of `AGT-R6`, but what it says comes from a stranger.

### 9.1 The version of the instructions (`fsh/core/versions.py`)

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `VER-R1` | A session follows the active version as the store keeps it; a page changed on the disk changes no session before the version is activated, by the record of a passed gate (`fsh-cards`, `fsh-people`) or by the owner in a terminal | a page changed: the session follows the old one and says that a newer one waits | the session follows the changed page; an agent activates it |
| `SKL-R8` | A skill has at most one active version; activating one retires the other in the same step | A active, activate B: only B | A and B active |
| `SKL-R9` | Only an active version stores cards; a retired one may finish a run that began before, a frozen one not | the run began before the change | a new run with a retired version |

The pages are those in `session/` of `fsh-cards`, `fsh-people` and `fsh-read`. The version is the first 12 characters of a SHA-256 over them; other line ends are the same version. The first one that a store sees becomes active, each later one waits as `draft`. The state is asked in the transaction that stores a card or an answer. The owner activates in a terminal of their own. For `fsh-cards` and `fsh-people` a record of the gate does it too (06 §2.4), when the next session begins: it stands in `evals/gates/<skill>-<version>.json`, names the version in use and the one on the disk, and each rule holds for its numbers, worked out again. **A record makes only a draft active.** A version that was in use before, retired, frozen or taken back, comes back only by the owner. What a record cannot stop: somebody who can write into the folder of fsh. A person who commits by hand stores `by-hand`.

---

## 10. The steps of a site (`fsh/browser/{steps,learn}.py`, `skills/fsh-read/sites/`)

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `LAY-R1` | `read` stores only when the least number of items is there and 80 % have text, author, time and link | 8 of 10, least 5 | 7 of 10 stores 7 |
| `LAY-R2` | Two failures in a row on different addresses, or a wrong item in the 30-day check, break the steps | 1 failure, a good read | 2 failures, marks still used |
| `LAY-R3` | Steps allow nothing that `sources.yaml` does not | `/{name}` | `/settings`, a control "Follow" |
| `GAT-R5` | New marks count when they give the same four fields for 14 of 15 items pointed at on 3 pages | 14 | 13; 15 on 2 pages |

**A page of steps** is `<site>.md` with a head for the program and a few words for the agent. It is no skill and has no `SKILL.md`; `steps.py` alone reads it. A head that is not understood as a whole is refused as a whole.

```yaml
version: 1                 # a whole number below 1,000; other marks need another one
state: draft               # draft | tested (then with tested_on: <day>) | broken
open: []                   # these three help the agent and allow nothing: each is asked of sources.yaml and the guard, every time (LAY-R3)
find: "https://…{words}"
controls: []
timeline:                  # a kind of page: any name; the first kind that fits the address counts
  address: ["https://site.example/{name}"]
  item: "article"
  text: "div[lang]"
  author: "a:has(time)@href"
  time: "time@datetime"
  link: "a:has(time)@href" # or `page`: the page shows one post, and its address is that of the post
  min: 5
```

- **A mark** holds names of tags, attributes and classes, and roles, with the few fixed words of `steps.py` (`itemprop`, `rel`, the parts of a link such as `/status/`, `:has(…)`, `:nth-of-type(n)`). No test id, no id and no text: these can hold a stranger's name. One grammar checks the pages of fsh, learned marks and the file of this computer. An attribute counts only for the author's link, the time and the link; the text is always what a person sees.
- **Marks pass no check of the browser.** They only say where to look. The walk of §4 decides what is visible, leaves out `never`, cuts out the user's name and cuts long texts. A field inside another item, a `blockquote` or a card that is a link belongs to that one and not to the post around it. The link is judged by the guard, and the time has to be a time.
- **A time** is a day only when the page names one with its year. "3 days ago" and "Dec 12" stay as they stand, in `extra.time_said`, and `published_at` stays empty.
- **What is judged is the whole page,** not what the agent has named. Numbers are whole, without rounding. An incomplete post is never stored, also from a good page. A page of no known kind, an error page and the page itself store nothing, are no failure, and the answer says so. A search without a result fails only when the agent calls `read`.
- **The state** begins as the page says and lives in `sites.db.steps` beside `sites.db`: state, version, learned marks, failures in a row as hashes of an address, the day of the last look. `draft` becomes `tested` when a session has stored the least number of complete posts and has ended without a stop sign. A failure on the same address counts once, also with another query, unless the kind of page names that part of the query (`item?id={id}`). Every change is one transaction that reads first, and only a session that works with the version that counts now changes anything. A newer version of the page of steps starts anew. `fsh site allow` gives broken steps another try, because the pages then show more.
- **Broken** steps start no session and cost no step: `LAYOUT_CHANGED`, with the command that repairs them. The loop leaves the site out, and its items wait.
- **A site without a page of steps,** and one that the user has added, is read by the general rule for every page (`article`), as version 0.

**Learning.** `fsh site learn <site>` is a locked session (§9) with the eight tools and `mark`, which takes pairs of a number and a field (`item`, `text`, `author`, `time`, `link`). `read` stores nothing in it. fsh takes the elements behind the numbers, collects their possible marks in this order: those that counted before, a property, a role, the pattern of a link, the place in the page; and tries each on every post that was named, with the functions that `read` uses. The same post twice is one, and three pages are three addresses. The new marks must also pass `LAY-R1` on the page that is open. They replace those of the kinds of page on which they were right. The answer to an agent has numbers, a state and codes; only a person sees the marks. On a `tested` site five posts are compared first: all right begins the next 30 days, one wrong breaks the steps. Nothing starts this by itself; `fsh site list` says when it is due.

**What this does not see.** Marks that find four plausible fields which are not the right ones look complete until the next check. A program that points at the wrong places on purpose makes wrong marks; they widen nothing, and posts that are stored by them still stood on the page.
