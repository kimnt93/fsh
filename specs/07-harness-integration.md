# 07 — Harness Integration and CLI

fsh is used through AI harnesses. The skills in `skills/` are the main interface; the `fsh` CLI is the shared entry point for scripts, the browser, and installation.

---

## 1. `fsh` CLI (Python package `fsh/`)

| Command | Runs on | Purpose |
|---|---|---|
| `fsh kb …` | remote | database CLI (01 §6) |
| `fsh eval …` | remote | evaluation (06 §3) |
| `fsh explore add <target> [--priority]` | remote | user seed → `explore_queue` |
| `fsh review list|decide --type person` | remote | whom a text means: the questions, best hints first, and the answers: an agent's is a proposal, except a `new` that may stand (03 §5.2) |
| `fsh persons review` | remote | the owner answers the same questions one by one, in a terminal; without one it only lists (03 §5.2); `--answers '…'` stores what they answered on the page of the dashboard (15 §2.1) |
| `fsh feedback <type> <id> <+1|-1> [comment]` | remote | user feedback |
| `fsh agent read|cards|people|run|check|use` | where the browser runs | locked sessions (04 §9) |
| `fsh install <harness|all>` | remote (and local if the user runs a harness locally against a remote over SSH) | register harness integrations (§2) |
| `fsh skill list|show|activate|gate` | remote | the skills of fsh and the version that the sessions follow (04 §9.1), and whether a changed one may count (06 §2.4); `activate` and `gate` are the owner's |
| `fsh home [move]` | everywhere | the home folder in use and why; copy it to another folder (00 §6) |
| `fsh` (no args) | remote | `kb stats` in text form |

Remove from the CLI: `vector_search`, `rag_search` (old `finsocnet/search.py`), Chroma stats, `hypotheses` listing (replaced by cards).

`install.sh` installs the package with `uv tool install` so `fsh` works outside the repo (`finsocnet` starts the same program until 2027-06-30).

---

## 2. Harness Registration

Unchanged targets:

| Harness | Path |
|---|---|
| Claude Code | `~/.claude/commands/finsocnet.md` (+ `~/.claude/skills/`: copies of `skills/*`) |
| OMP | `~/.omp/agent/extensions/finsocnet.ts` |
| Pi Coding Agent | `~/.pi/agent/extensions/finsocnet.ts` |
| Hermes | `~/.hermes/skills/research/finsocnet/` |
| OpenAI Codex | `~/.codex/skills/finsocnet/` |
| OpenClaw | `~/.openclaw/skills/finsocnet/` |

Installer rules:
- Generated files reference the repo path (`FINSOCNET_HOME`) and run commands with `uv run --project $FINSOCNET_HOME …`; an installed package without a checkout renders `fsh …` instead.
- For harnesses that support agentskills.io skills, each of the six skills is **copied** (ADR-018). Every copy holds `.fsh.json` with the SHA-256 of each file that fsh wrote. A copy whose sums still fit is replaced by the next `fsh install`; one that the user has changed stays, and a line names it with the command that replaces it: `fsh install <harness> --replace <skill>` moves theirs to `~/.config/finsocnet/replaced/` first. A skill for developing fsh (`.agents/skills/fsh-*`) is never installed, and the package does not hold it (`SKL-3`).
- `~/.config/finsocnet/installed.json` lists what was made for each harness, also after an install that broke off, with the SHA-256 of each file that is no part of a copy: the slash commands and the extension of OMP and Pi. For these the same holds as for a copy, on install and on uninstall; their names for `--replace` are `finsocnet` and `finsocnet:<command>`. An older fsh kept no sums. So a file of it whose bytes are not those of today goes to `replaced/` before the new one is written or the old one goes away, and one line says so for all. Something is fsh's own when the list names it, or its own sums or its target prove it, and it is still what fsh makes. Only that is replaced, repaired or removed. Everything else with the same name stays, and a line says so (`SKL-7`).
- An older fsh made links into `skills/` or `.agents/skills/`, for about fifty skills. `fsh install` takes away those that it made and puts the six copies there. A second run changes nothing. A skill that `config/skills.lock.json` names belongs to somebody else and stays.
- Nothing is written into the skill folders of fsh itself, when a folder of a harness is a link to them.
- `fsh install --uninstall <harness>` removes what it created.
- Persons with `visibility='private_source'` are excluded from anything the installer exports or caches.

---

## 3. Slash Commands

Defined once in `commands/` (source of truth) and rendered per harness by the installer.

| Command | Behaviour |
|---|---|
| `/finsocnet` | `kb stats` summary: persons, sources, contents by status, cards, citations, consensus top 10, open gaps, queue, session health |
| `/finsocnet:search <question>` | run `fsh` (03 §4) |
| `/finsocnet:card <id>` | `kb card get <id> --citations --links` rendered with links and timestamps |
| `/finsocnet:person <id or name>` | profile, aliases, appearances, `person_stats` |
| `/finsocnet:strategy <person> [category] [--rebuild]` | `fsh rulebook get … --render markdown`; `--rebuild` runs `fsh-answer` first |
| `/finsocnet:compare <person,person> <topic>` | `fsh-answer` compare procedure |
| `/finsocnet:explore <target>` | `fsh explore add` + one `fsh-read` step for it |
| `/finsocnet:explore-step` | one `fsh-read` step (for loops/schedules) |
| `/finsocnet:mine <content_id>` | `fsh agent cards <content_id>` |
| `/finsocnet:gaps` | open gaps with asked counts |
| `/finsocnet:improve` | one `fsh-improve` run; reports fixes and lessons |
| `/finsocnet:feedback <type> <id> <+1|-1> [comment]` | records feedback |
| `/finsocnet:skills` | `fsh skill list` |

Removed: `/finsocnet:rag`, `/finsocnet:view <hypothesis id>` (replaced by `/finsocnet:card`).

---

## 4. Documentation

`AGENTS.md` is the short form of these documents for an agent, `README.md` and `docs/` are for people, `INSTALL.md` is for both.

---

## 5. Skills of others

Up to migration 020 fsh could fetch, check and install a skill of somebody else. That is gone (ADR-018): agent programs have a way of their own for it, and fsh does not need it. What was installed stays, with its entry in `config/skills.lock.json`. What the check `H6` guarded, that no foreign skill changes the instructions of fsh, holds `VER-R1` now, against every writer.
