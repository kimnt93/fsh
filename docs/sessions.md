# Sessions and the login window

Some sites show a text only to somebody who is logged in. **You log in yourself, in a real Chrome window that belongs to fsh.** The login stays in one folder of this computer. fsh never asks for a password, a cookie or a token, and it copies no login from another browser or computer.

What fsh does with the login: nothing yet. In this version the readers fetch public pages over plain HTTP, and no command of fsh reads a site with a warning, also not one that you have turned on. The agent's part of the browser is there and tested, and the first steps that use it come with a later change.

## Is this computer ready?

```bash
fsh browser doctor
```

It starts Chrome once with an empty profile, on a screen of its own, closes it again, and names what is missing: the browser, its sandbox or a screen. It changes nothing. It also names what the earlier way of logging in left here (see [below](#what-the-earlier-version-left)).

Missing parts are installed by the owner of the computer, not by an agent. For Debian and Ubuntu there is a script that shows every step and changes nothing until you say so:

```bash
bash scripts/setup_browser.sh                      # shows the steps, changes nothing
sudo bash scripts/setup_browser.sh --do-it         # does them; a second run does only what is missing
bash scripts/setup_browser.sh --take-back          # shows the way back; with sudo and --do-it it goes it
```

It installs Google Chrome from Google's own package source (`dl.google.com`, the key checked against its fingerprint), Xvfb (a screen without a monitor) and x11vnc (it shows that screen to you) from the servers of your system, and makes a user name `fsh-browser`. The way back removes only what the script made, and never the folder of that user name, because a login may be in it.

A downloaded Chromium, such as the one of Playwright, is not enough: many systems give it no sandbox, and fsh never starts a browser without one.

## Log in

```bash
fsh browser login https://example.com/login
```

This command is for you, not for an agent; it runs only in a terminal. A plain Chrome window opens, without any control channel: fsh does not see what you type. Log in, then **close the window**. Only you close it: Ctrl-C, a closed terminal or the end of fsh leave it open.

While the window is open the agent has no browser and gets exit code 3 (`WITH_USER`). While the agent has the browser, the window does not open.

**On a server without a screen:**

```bash
fsh browser login https://example.com/login --view
```

The window then stands on a private screen, and the terminal prints an address on 127.0.0.1, the `ssh -L` line for your own computer, and a password for a VNC viewer.

- The picture is reachable on 127.0.0.1 only. The `ssh` line carries it to your computer, encrypted.
- The password is random and good for one login. For the next viewer the terminal prints a new one. After a few wrong tries the picture ends; the window stays.
- The password stands in your terminal alone: in no list of processes, no log and no file that stays.
- The picture ends when you close the window. When the connection breaks, the window stays; type the same command again to see it.

With a screen of your own over the network, `ssh -X` and the command without `--view` work too.

## Sites with a warning

Some sites warn against programs, or nobody knows what they want: X, Reddit, YouTube, LinkedIn and others. `fsh site list` shows them. **Every one is off until you turn it on:**

```bash
fsh site list                # on, off or stopped, and the steps used
fsh site warning x           # what the site says, with link and day; what can happen to your account; the limits
fsh site on x                # shows the warning; you type the name of the site
fsh site login x             # opens the login window at the site
fsh site logout x            # you log out there, then fsh deletes its cookies and storage here
fsh site logout --all        # deletes the whole browser profile, with every login
fsh site off x               # anybody may do this, at any time
fsh site resume x            # go on after a stop, when you have looked into the site
fsh site allow x <address>   # one more address from which a page of the site may load a list
fsh site add <address>       # another site; it is off, and nobody has read its terms
```

- `on`, `login`, `logout`, `resume`, `allow` and `add` are for you alone. They run only in a terminal, and you type the name of the site. There is no option, setting or file instead.
- When the text of a warning changes, a limit in it included, the site is off again.
- The limits for the agent, once it can read there: at most 60 steps (20 on some sites) in any 24 hours, with five seconds from step to step. A step is counted before it is taken. A page belongs to one run until that run closes it or takes no step for ten minutes, and at most three pages are open.
- A site can be stopped, for example when it shows a check. Nothing goes there then until you type `resume`.
- No plain request goes to any of these sites, on or off: only the browser may open them.

## Where the login is

In `~/.local/state/fsh/browser`, and nowhere else. The folder has mode 0700, lies outside fsh's home folder and outside every git checkout, so no backup and no `fsh home move` copies it. fsh refuses a folder that is open to others, is a link, or lies in such a place, and says why; it corrects nothing there by itself.

`sites.db` in the same folder holds the switches and the counts. When it is missing, every site is off; when it cannot be read, nothing goes out.

To forget one login: `fsh site logout <site>`. To forget all: `fsh site logout --all`. Old bytes can stay in the history and the cache of the browser after the first; the second deletes them too.

Chrome runs with its sandbox, with the settings that Playwright, the library that drives it, always uses, with a window size, and with one more setting, `--password-store=basic`: no question for a key ring appears. No port is opened, no proxy is set, and nothing hides that the browser is driven. A test in `tests/canary/` looks at the running Chrome for all of this, and plants three invented session values to check that they are found nowhere outside the profile.

## What this does not protect against

- **Programs that run under your user name can read the folder.** That includes an agent that may run any command. fsh keeps its own commands away from the login; it cannot keep away a program that ignores them.
- **The same programs can turn a site on.** They can write `sites.db`, imitate a terminal and type the name, or change the code of fsh. The switch binds fsh and an agent that uses its commands. It is no lock against another program.
- **A user name of its own for the browser is a lock only when agents cannot become that user or root.** `sudo` without a password, or membership in the group `docker` or `lxd`, lets them. `scripts/setup_browser.sh` looks for these three and warns; it changes no rule and no group. fsh itself does not use the name `fsh-browser` yet: `fsh browser login` works in the folder of the user who types it.
- **A site can still object.** Being logged in gives no permission to read a site with a program. That is why such a site shows you its warning before you turn it on, and why your account there may still be limited or closed.

## What the earlier version left

Earlier versions copied cookies from your own browser to the server and drove a Chrome with an open port. Both are gone, and nothing reads what they left. `fsh browser doctor` names it; **only you delete it**, when you do not need it any more:

| Place | What it is |
|---|---|
| `browser-profile/` in the home folder of fsh (or `BROWSER_PROFILE_DIR`) | the browser profile; it may hold logins |
| `sessions/` in the home folder of fsh | the sessions that were sent here; they may hold cookies |
| `~/.config/finsocnet/age_identity.txt` (or `AGE_IDENTITY_FILE`) | the key that opens such bundles |
| `~/.config/finsocnet/remote.toml`, `~/.local/share/finsocnet/bundles` | on the computer you exported from: the address, and the bundles |

To make the copied logins worthless, log out on the sites (most have "log out everywhere").

The design and its rules: [`specs/04-sessions-browser.md`](../specs/04-sessions-browser.md).
