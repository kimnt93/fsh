# Your login and the browser of fsh

Some sites show a text only to somebody who is logged in. **You log in yourself, in your own browser, and bring that login to fsh**: the cookies of one site, from a file or a paste. fsh keeps them in a browser of its own on this computer. It never asks for a password, and it takes no login out of another browser by itself.

What fsh does with the login: it reads, and nothing else. It posts nothing, follows nobody and sends no message. In this version the reader is there and tested, but no command gives it to an agent yet; that comes with the next change.

## The browser

fsh drives a Firefox of its own, without a window. It is loaded once, after a yes:

```bash
fsh browser install          # shows what is loaded, from where and how large it is, and asks
fsh browser doctor           # starts it once in an empty folder and says what is missing; changes nothing
```

- It comes from `cdn.playwright.dev`: Firefox, and FFmpeg, which Playwright always brings along and fsh never uses. About 110 MB to load and 330 MB on the disk, in `~/.local/state/fsh/firefox`. It needs no admin rights and touches no browser of yours.
- Some systems lack a library that Firefox needs. `fsh browser doctor` names it. Installing it is the only step that needs admin rights, and only the owner of the computer does it.
- Security fixes come only with a newer Firefox. When yours is older than 45 days, `fsh browser doctor` says so: update fsh, then type `fsh browser install`.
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
fsh site list                # on, off or stopped, and the steps used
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
```

- `on`, `import`, `logout`, `resume`, `allow` and `add` are for you alone. They run only in a terminal of your own, and you type the name of the site. There is no option, setting or file instead.
- When the text of a warning changes, a limit in it included, the site is off again.
- The limits: at most 60 steps (20 on some sites) in any 24 hours, with five seconds from step to step. A step is counted before it is taken. A page belongs to one run until that run closes it or takes no step for ten minutes, and at most three pages are open.
- No plain request goes to any of these sites, on or off: only the browser may open them.
- **A site can still object.** A login gives no permission to read a site with a program. The small limits lower the risk for your account; they do not remove it. fsh hides nothing: it uses no proxy, no false user agent and no way around a check.

## Read only

Two checks stand between an agent and a site, and both must say yes. They know elements and requests, not sites, so they hold on a page that nobody has seen before.

1. **The element.** A click needs a number from the last look at the page, and the element is described again at the click. It must be a tab, a fold or a button that only shows more ("show more", "next page", "view 9 replies"). A button that follows, likes, replies, sends or buys is never pressed, and neither is one that fsh does not know. A link is not clicked: fsh opens its address if it is a page of the site.
2. **Each request of the page,** whoever starts it. Only the hosts of the site and its hosts for pictures and scripts; only reading (`GET`, `HEAD`, `OPTIONS`); no address with an action or a private part in it, such as `/follow`, `/messages` or `/settings`. Before the first page fsh sends a planted `POST` itself. If the check does not catch it, no page opens (`GUARD_OFF`).

What this costs:

- A site that loads its lists by `POST` shows an empty list, until somebody has read that request and allowed it. `fsh site steps x` shows you what was stopped, and `fsh site allow x POST <address> <operation>` allows one operation. Read it first: a request that changes something can go to the same address.
- fsh fills in no form and answers no cookie notice.

What it misses: **a site can hide a change behind a `GET` with a harmless name.** In the 60 clicks that fsh is tested with, two of this kind get through. And reading leaves traces: view counts, read marks, and on some sites the list of who has looked at a profile.

What the page says is text of a stranger. An answer holds only what a person could see on the page, between two marks with a new random number, and a page that gives orders to an agent gets nothing by it from fsh.

## Where the login is

In `~/.local/state/fsh/browser/sites/<site>`, one folder for each site, and nowhere else. The folder has mode 0700, lies outside fsh's home folder and outside every git checkout, so no backup and no `fsh home move` copies it. fsh refuses a folder that is open to others, is a link, or lies in such a place, and says why; it corrects nothing there by itself. One process at a time has the folder of a site.

`sites.db` beside them holds the switches, the counts, the end of each login and your account names there. It holds no cookie. When it is missing, every site is off; when it cannot be read, nothing goes out.

Firefox runs with its sandbox and with an environment that fsh writes itself: no variable of your shell reaches it, such as a proxy or a switch for the sandbox. After each start fsh looks at the running processes and ends them if one page process has no filter. No port is opened. Tests in `tests/browser/` look for planted cookie values in every file and all output outside the folder of the site.

## What this does not protect against

- **Programs that run under your user name can read the folder.** That includes an agent that may run any command. The cookies in it are as good as your login. fsh keeps its own commands away from them; it cannot keep away a program that ignores them.
- **The same programs can turn a site on.** They can write `sites.db`, imitate a terminal outside every agent program and type the name, or change the code of fsh. The switch binds fsh and an agent that uses its commands. It is no lock against another program.
- **A copy of a login is a second key to your account.** Some sites bind a login to the browser it came from and end it, or ask you to log in again. When you change your password or choose "log out everywhere", the copy in fsh ends as well.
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
