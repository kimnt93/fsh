# Install, upgrade and remove fsh

fsh is a command, `fsh`, and a set of skills with which your agent program uses it. The skills are part of the package, so both are always of the same version. The commands on this page name no version and give the newest fsh.

| You want | Go to |
|---|---|
| your agent to do it | [the text for your agent](#the-text-for-your-agent) |
| to do it yourself | [Install](#install), [Check](#check) |
| a newer fsh | [Upgrade](#upgrade) |
| to see what goes where | [What stands where](#what-stands-where) |
| to take it away again | [Remove](#remove) |

You need [`uv`](https://docs.astral.sh/uv/getting-started/installation/) and `git`. `uv` loads a Python (3.12 or newer) when there is none. No step needs `sudo`. fsh is tested on Linux, and the browser for sites that want your login runs only there ([Your login and the browser](docs/sessions.md)).

## The text for your agent

Copy this and give it to your agent program:

```text
Install fsh on this computer, or upgrade it when it is already there.

Follow this page step by step:
https://github.com/lazyquant-org/fsh/blob/main/INSTALL.md
Begin with "fsh home". If it answers, fsh is installed: do the part "Upgrade". Else do "Install".

- Take fsh only from github.com/lazyquant-org/fsh. No sudo, and no download that is piped into a shell.
  If uv or git is missing, tell me and wait.
- Install the skills only for the agent programs that I name. Ask me which. You are probably one of them.
- fsh leaves a file or a link of mine alone and says so in a line. Show me these lines, and delete nothing.
- Do not turn on a site, bring a login or open one: only I do that, in a terminal of my own. Never ask me
  for a password, a cookie or a token.
- Delete no database and no data folder.
- Do the part "Check". Then tell me what you installed, for which programs, and what "fsh home" says.
```

## Install

**1. The command.**

```bash
uv tool install "fsh @ git+https://github.com/lazyquant-org/fsh"
```

The last line says `Installed 2 executables: finsocnet, fsh`. `finsocnet` is the old name of the same program. If your shell does not find `fsh`, run `uv tool update-shell` and open a new terminal.

**2. The database.**

```bash
fsh kb init
```

It makes the one file with all the knowledge, `~/.lazyquant/db/fsh.db`, and changes nothing when the file is there. A database from an earlier version stays in use where it is. To keep it on a PostgreSQL server of yours instead: [Configuration](docs/configuration.md#postgresql).

**3. The skills and slash commands for your agent program.** Name yours: `claude`, `codex`, `omp`, `pi`, `hermes` or `openclaw`. `shared` is `~/.agents/skills`, which several programs read. `all` writes for each of them, also for those that you do not have.

```bash
fsh install claude
```

Then start your agent program anew: some look for skills only at the start.

It copies six skills there, and the slash commands. **Then choose the program that reads texts for you,** once. It has to be signed in: start it yourself, as you always do, and sign in. fsh opens no login of it and cannot tell. Then `fsh agent use claude`, or another one from `fsh agent check`. It works without a shell ([why](docs/sessions.md#an-agent-reads-for-you)); without it no cards are made.

**From a checkout instead,** when you want to change fsh or follow its source:

```bash
git clone https://github.com/lazyquant-org/fsh
./fsh/install.sh
```

The script installs the command from this folder, and copies the skills for all agent programs. Then do step 2.

Speech to text and scanned pages are extras: [Two extras](docs/getting-started.md#two-extras). The browser for sites that want your login: [Your login and the browser](docs/sessions.md).

## Check

```bash
fsh home
fsh kb doctor
fsh skill list
```

| Command | It must say |
|---|---|
| `fsh home` | where the database is and why, and under `package` where the skills are |
| `fsh kb doctor` | `"ok":true` at the beginning |
| `fsh skill list` | the six skills; those with instructions for a session name the `active` version |

In your agent program `/finsocnet` shows what the database holds; a new one is empty. [Getting started](docs/getting-started.md) goes on from here.

## Upgrade

**The command alone:**

```bash
uv tool upgrade fsh
fsh kb migrate
fsh install claude
```

**A checkout:**

```bash
git -C fsh pull --ff-only
./fsh/install.sh
fsh kb migrate
```

- `fsh kb migrate` brings the database to the new version when it needs that, and makes a backup first.
- `fsh install` with the name that you installed for brings the copies to the skills of the new version. **Run it after every upgrade.** It changes only what it made itself: a file or a link of yours with the same name stays, a skill or a slash command in which you have changed something too, and a line says so, with the command that replaces it. A second run changes nothing.
- `fsh skill list` says when newer instructions for the sessions wait. They count when you type `fsh skill activate <skill>` in a terminal of your own, or by themselves when fsh brings the record of a passed gate with them (`fsh-cards`, `fsh-people`; [Skills](docs/skills.md#the-gate-when-a-changed-version-counts)).

**From a version with about fifty skills** (before migration 020):

- `fsh kb migrate` is needed. Until then an agent gets an error instead of an answer from most commands.
- `fsh install` takes the old links and copies away and puts the six skills there. Until then your agent program still reads the old ones, whose commands are gone. [Where each one went](docs/skills.md#where-the-skills-of-before-went). The old slash commands go to `~/.config/finsocnet/replaced/`, in case you had changed one; delete them when you had not.
- `fsh agent use <program>`, when you have not chosen one: your chat agent does not read stored texts any more, whoever has fetched them.
- A skill of somebody else that you had installed into fsh stays where it is; fsh installs and updates such skills no more. `fsh tui` is gone: `fsh dashboard` shows your knowledge.

Then do [Check](#check).

## What stands where

| Folder | Holds |
|---|---|
| what `fsh home` names as `db` | the database; its backups lie in `backups/` beside it |
| what `fsh home` names as `home` | models, pictures and everything else that fsh writes, and a database from an earlier version; [Configuration](docs/configuration.md#home-folder) says how to move it |
| the folders of your agent programs, such as `~/.claude/skills` and `~/.claude/commands` | copies of the six skills, and the slash commands |
| `~/.config/finsocnet/installed.json` | the list of what `fsh install` made; `replaced/` beside it holds files of yours that `--replace` has moved away, and slash commands of an earlier version |
| `~/.local/state/fsh` | the Firefox of fsh and the logins that you brought, if any |

## Remove

```bash
fsh install all --uninstall
uv tool uninstall fsh
```

The first command takes away exactly the copies and files that `fsh install` made, but for what you have changed in them; run it before the second. **Your data stays:** the database, the logins and the list above are not touched. `fsh site logout <site>` ends a login; you type it in a terminal of your own, before you remove the command. When you want no trace, delete the folders of the table yourself, and the checkout if you have one.
