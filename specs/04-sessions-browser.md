# 04 — Login Window and Browser

The user logs in to a site in a real Chrome window that belongs to fsh, and the login stays in one protected folder of the computer (ADR-010). The agent's browser is the same Chrome on the same folder, never at the same time (ADR-011). How to use it: [`docs/sessions.md`](../docs/sessions.md).

It replaces the session bridge (export of cookies, encrypted transfer, import) and the agent browser with an open port of 2026-10. Their text is in the history of this file. Nothing reads what they left; `fsh browser doctor` names it, and only the user deletes it.

---

## 1. Parts

| Part | What it holds |
|---|---|
| `fsh/browser/chrome.py` | the profile folder, who has it, and the start for the agent: `start(profile: Path, screen: str) -> BrowserContext` |
| `fsh/browser/window.py` | the login window: `user_window(profile: Path, urls: list[str], view: bool) -> None`; the private screen; the picture for a VNC viewer |
| `fsh/core/sites.py`, `fsh/commands/site.py` | the sites with a warning: `fsh site …` (§6) |
| `fsh/commands/browser.py` | `fsh browser doctor`, `fsh browser login [<address> …] [--view]`; a process of its own, never the helper process |
| `scripts/setup_browser.sh` | installs Chrome, Xvfb and x11vnc and makes a user name for the browser; only the owner of the computer runs it |
| `logic.json`, `logic/` | the rules below, a TLA+ model of who has the profile, planted faults |
| `tests/canary/` | the real Chrome with its sandbox on pages at 127.0.0.1, with invented session values |

Exit codes: `WITH_USER` 3 (the window is open), `BROWSER_MISSING` 7 (no browser installed), `BROWSER_UNAVAILABLE` 7 (it did not start, or not as the rules say).

---

## 2. Rules

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `SES-R1` | No session value stands outside the profile | 3 planted, 0 places | 1 place in a log |
| `SES-R2` | The profile has mode 0700 and lies outside fsh's home folder and any git checkout | `~/.local/state/fsh/browser` | 0755; `data/browser` |
| `SES-R3` | Agent and user never have the profile at the same time | window closed 12:05:00, step 12:05:01 | step 12:04:59 |
| `SES-R4` | Chrome starts with its sandbox, Playwright's own flags and a window size, nothing else | these | plus `--no-sandbox`, a port, `--proxy-server`, `--user-agent`, `AutomationControlled` |

`--password-store=basic` is the one exception to `SES-R4`: without it Chrome waits for a key ring that a server does not have.

---

## 3. How the rules are kept

- **The holder of the profile is the browser, not fsh.** Whoever starts a browser takes a file lock first and then looks for a Chrome or a Playwright driver that still uses the profile. The lock is handed on to Chrome, so it lasts as long as Chrome runs, also when fsh has ended.
- **The window is plain Chrome**, without a control channel. Only the user closes it: Ctrl-C, a closed terminal or the end of fsh send it no signal. A second Chrome hands its address to the first and ends at once; fsh waits for the profile to be free, not for one process.
- **The agent's Chrome is held through a pipe** by Playwright 1.66.1, an exact version, because its flags are part of `SES-R4`. After the start fsh reads the running process: its flags, the sandbox of its page processes, and that neither Chrome nor the driver waits for a connection. Anything else ends it.
- **The environment is a list of allowed names.** `DEBUG`, `DEBUGP`, `PWDEBUG`, a proxy, a key log or a preloaded library of the caller reach neither Chrome nor the driver.
- **The folder is refused, not repaired,** when it is a link, belongs to somebody else, is open to others, or lies in fsh's home folder or a git checkout.
- **The picture (`--view`)** comes from x11vnc for one viewer at a time. fsh waits on 127.0.0.1 alone and starts x11vnc for each connection, with a random password of 8 characters (more do not count in VNC) that is good for one login. It stands in the user's terminal, and until x11vnc has read it in a file of mode 0600 in the profile folder. A few wrong passwords end the picture, never the window.

---

## 4. What the rules do not cover

- A program that runs under the user's name can read the folder, write `sites.db`, or imitate a terminal and type the name of a site. A user name of its own for the browser is a lock only when agents can become neither that user nor root: not with `sudo` without a password, nor through the groups `docker` or `lxd`. The setup script warns about these three. fsh does not run the browser under another name yet.
- The rules say nothing about whether a site may be read. §6 does: a site with a warning is off until the user turns it on (ADR-007).

---

## 5. Plain requests (`config/sources.yaml`, `fsh/core/{sources,budgets,robots,http}.py`)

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

## 6. Sites with a warning (`fsh/core/sites.py`, `fsh/commands/site.py`)

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| `SIT-R1` | No request to a site before the user typed its name under the present warning; a changed warning switches it off | typed in a terminal | piped; warning changed since |
| `SIT-R2` | At most the site's steps (60, 20) in any 24 h, counted before they are sent; a clock set back frees none | step 60; the next 24 h after the first | step 61; 23 h 59 min after |
| `SIT-R3` | Two steps on a site start at least 5 s apart | 5.000 s | 4.999 s waits |
| `SIT-R4` | A site's page belongs to one run until it closes it or takes no step for 10 min; 3 pages in all | run 8 after 10 min 0 s | after 9 min 59 s; a fourth page |
| `SIT-R5` | After a stop sign 0 requests until the user resumes; anyone may stop | resumed in a terminal | a step the next day; the agent resumes |

`take_step(db, site, run, kind, now)` is asked before every step and answers in one transaction: a `Step`, which is counted already, or a `Refusal` with its code (`SITE_OFF`, `SITE_STOPPED`, `WITH_USER`, `LIMIT_REACHED`, `SITE_BUSY`). Nothing calls it for a real site yet: the commands that open pages come with a later package.

`sites.db` lies in the browser folder (`SES-R2`), mode 0600, never in `knowledge.db`. When it is missing every site is off; when it cannot be read nothing goes out. `fsh site logout` lets the user log out at the site first and then deletes its cookies and storage from the profile; `--all` deletes the profile and keeps `sites.db`.

`logic.json` holds these rules with their tests. `SIT-R2`, `SIT-R3`, `SRC-R1` and `SRC-R2` are proved in Lean for every history of requests (`logic/lean`), and `SIT-R4` is checked in TLA+ (`logic/tla/Pages.tla`); shared cases and recorded runs tie both to the code.
