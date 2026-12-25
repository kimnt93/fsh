# 04 — Login Window and Browser

The user logs in to a site in a real Chrome window that belongs to fsh, and the login stays in one protected folder of the computer (ADR-010). The agent's browser is the same Chrome on the same folder, never at the same time (ADR-011). How to use it: [`docs/sessions.md`](../docs/sessions.md).

It replaces the session bridge (export of cookies, encrypted transfer, import) and the agent browser with an open port of 2026-10. Their text is in the history of this file. Nothing reads what they left; `fsh browser doctor` names it, and only the user deletes it.

---

## 1. Parts

| Part | What it holds |
|---|---|
| `fsh/browser/chrome.py` | the profile folder, who has it, and the start for the agent: `start(profile: Path, screen: str) -> BrowserContext` |
| `fsh/browser/window.py` | the login window: `user_window(profile: Path, urls: list[str], view: bool) -> None`; the private screen; the picture for a VNC viewer |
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

- A program that runs under the user's name can read the folder. A user name of its own for the browser is a lock only when agents can become neither that user nor root: not with `sudo` without a password, nor through the groups `docker` or `lxd`. The setup script warns about these three. fsh does not run the browser under another name yet.
- The rules say nothing about whether a site may be read. Sites that warn against automated reading are closed (`README.md` §5.2).

---

## 5. Budgets (`config/budgets.yaml`, `fsh.core.budgets`)

- `default` applies to a platform without its own entry; each entry has `per_minute`, `per_hour`, `per_day`, `min_delay_ms`, `max_delay_ms`.
- A "unit" = one page or one API request.
- `charge(platform)` increments `budget_usage` for minute/hour/day windows in one transaction; if any window is full → `BUDGET_EXHAUSTED` with `retry_after_sec` = seconds to the window end.
- APIs with their own limits (Stack Exchange `backoff`, HTTP 429 `Retry-After`) are honoured on top: `RATE_LIMITED` with that delay.
- An answer that asks for a login or a check, or refuses, ends the attempt. fsh tries no other address, network or identity.
