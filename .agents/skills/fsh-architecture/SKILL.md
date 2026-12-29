---
name: fsh-architecture
description: Where everything in the repository of fsh stands and which module decides what — the package, the commands of the database, adapters, the browser, locked sessions, the helper process, the page of the dashboard, skills, settings, migrations — and which decisions (ADRs) are final. Open it before you look for the place of a change, add, move or delete a file, a module, a command, a skill or a setting of fsh, or plan a feature. For developing fsh, not for using it.
license: MIT
metadata:
  author: finsocnet
  version: "1.0.0"
---

# How fsh is built

The spec is the source of truth: [`specs/README.md`](../../../specs/README.md) and [`specs/`](../../../specs/). If code and spec disagree, the spec wins; if the spec is ambiguous, ask. What is implemented and what is open stands in [`specs/09-checklist.md`](../../../specs/09-checklist.md).

## Before you plan

1. Read [`specs/README.md`](../../../specs/README.md): the principles (§2), the decisions (§3) and the hard rules (§4).
2. Read the documents of the part that you change (the table below).
3. The decisions are final. Do not reverse one; each says what would justify looking at it again. If a task seems to need something from "Never do", stop and report.

## Where things stand

| Folder | Holds | Read |
|---|---|---|
| `fsh/core/` | the rules and the data: one concept, one module | [`specs/00-conventions.md`](../../../specs/00-conventions.md) §1 |
| `fsh/commands/` | the commands of the database, one module per group; `fsh/run.py` runs one for a caller | [`specs/01-database.md`](../../../specs/01-database.md) §6, [`docs/cli.md`](../../../docs/cli.md) |
| `fsh/adapters/` | the readers of the open sources, behind `fsh read` | [`specs/05-platform-skills.md`](../../../specs/05-platform-skills.md) |
| `fsh/browser/` | the only code that starts a browser: folder, clicks, requests, steps of a site | [`specs/04-sessions-browser.md`](../../../specs/04-sessions-browser.md), ADR-011 |
| `fsh/agent/` | the only code that starts an agent program: the locked sessions and their prompts | [`specs/04-sessions-browser.md`](../../../specs/04-sessions-browser.md) §9, ADR-015 |
| `fsh/daemon.py`, `fsh/commands/daemon.py` | the helper process that answers reading commands fast | [`docs/cli.md`](../../../docs/cli.md#the-helper-process) |
| `fsh/installer.py`, `commands/`, `install.sh` | the slash commands and the copies of the skills in agent programs | [`specs/07-harness-integration.md`](../../../specs/07-harness-integration.md) |
| `skills/` | the six skills with which an agent **uses** fsh; `fsh install` and the package take skills from here only | [`docs/skills.md`](../../../docs/skills.md) |
| `skills/*/session/` | the pages that a locked session follows; `fsh/core/versions.py` keeps each version, and the user activates one | [`docs/skills.md`](../../../docs/skills.md) |
| `skills/fsh-read/sites/` | the pages of steps of the sites, read by `fsh/browser/steps.py`; no skill | [`specs/04-sessions-browser.md`](../../../specs/04-sessions-browser.md) §10 |
| `.agents/skills/` | the skills for **developing** fsh, such as this page | [`AGENTS.md`](../../../AGENTS.md) |
| `config/` | settings: `sources.yaml` alone says what fsh may read and how fast; `skills.lock.json` names skills of others that an older fsh has installed; nothing writes it any more | [`docs/configuration.md`](../../../docs/configuration.md) |
| `.env` | settings of one computer, see `.env.example`; no credentials | [`docs/configuration.md`](../../../docs/configuration.md) |
| `migrations/` | the schema, numbered; `migrations/postgres/` has it for a server | [`specs/01-database.md`](../../../specs/01-database.md) |
| `web/` | the page of `fsh dashboard`; its built form `web/dist` is committed | [`web/README.md`](../../../web/README.md), ADR-016 |
| `logic.json`, `logic/` | the rules of the risky logic with their proofs and planted faults | [`fsh-testing`](../fsh-testing/SKILL.md) |
| `tests/`, `evals/`, `bench/` | the tests, the golden sets of what an agent writes, the speed | [`fsh-testing`](../fsh-testing/SKILL.md) |
| `specs/`, `docs/` | the design with its decisions; the documentation for users | [`docs/README.md`](../../../docs/README.md) |

Two places are kept apart (`fsh/core/config.py`, the only module that decides where things are): the **package** (migrations, settings, skills: the checkout, or `fsh/_bundle` in an installed wheel) and the **home folder** (the database and everything that fsh writes).

## What decides the shape of a change

- **Scripts fetch, store, validate, search and score. The agent reads, judges and writes.** So a script never calls a model (ADR-002), detects a language or translates.
- **One store** (ADR-001, ADR-009, ADR-017): a SQLite file, or a schema of a PostgreSQL server. No second store beside it, no vector database, no torch. `fsh/core/db.py` is the one interface; only `lite.py` and `pg.py` (with `wording.py` and `words.py`) know which of the two answers.
- **One concept, one module.** Code for the database, the envelope, ids or the browser is not written a second time. A skill holds no script.
- **A new capability for users is a command, and a paragraph or a page in one of the six skills** ([how](../fsh-contributing/changing-a-skill.md)), not a skill of its own. A new source is a reader in `fsh/adapters/` after the contract in [`specs/05-platform-skills.md`](../../../specs/05-platform-skills.md), and a page in `skills/fsh-read/references/`.
- **An agent outside a session gets no word of a stored text.** A new command or column is decided for that before it is written (`fsh/core/outside.py`).
- **No folder per person** in `skills/` or here: rulebooks live in the table `person_skills` (P7).
- **A decision that reaches further than one module** is an ADR in `specs/README.md`, accepted by the owner.
