---
name: fsh-contributing
description: How a change of fsh becomes a pull request — the branch, the title of a commit, which documents, specs, skills and built files belong to the same change, what may never be in a public repository, and what the text of the pull request says. Open it before you commit, push, change a document of fsh, or open or update a pull request. For developing fsh, not for using it.
license: MIT
metadata:
  author: finsocnet
  version: "1.0.0"
---

# From a change to a pull request

- Work on a branch, never on `main`. Branches of planned work are called `fsh-<number>/<words>`, those of the skill `self-improver` `self-improve/<date>-<topic>`; it commits to `main` never.
- The title of a commit is `<type>(<area>): <what changes>`, such as `fix(fsh-34): a page that ends late takes no hop from the next one`. The types in use are `feat`, `fix`, `perf`, `refactor`, `test`, `docs`.
- A pull request goes to `main`, closes its issue with `Closes #<number>`, and its author does not merge it.

## The repository is public

No data, database, collected content, credential, cookie, key, personal path, mail address or computer name in a file, a commit, an issue or a pull request. `data/` is ignored; `.env` holds the settings of one computer.

## What belongs to the same change

| You changed | Also change |
|---|---|
| a command, its options or its answer | [`docs/cli.md`](../../../docs/cli.md), the SKILL.md that names it, the table in [`AGENTS.md`](../../../AGENTS.md), the recorded answers |
| behaviour that a spec describes | the spec, first; if code and spec disagree, the spec wins |
| the schema | a new numbered migration, [`specs/01-database.md`](../../../specs/01-database.md), the list in [`docs/operations.md`](../../../docs/operations.md) |
| a skill for users | its folder in `skills/`, its group in `fsh/core/taxonomy.py`, [`docs/skills.md`](../../../docs/skills.md) |
| how somebody installs, upgrades or removes fsh | [`INSTALL.md`](../../../INSTALL.md); other pages only name the shortest way and link to it |
| `web/` | `web/dist`, with `make web-build` |
| a line that a planted fault in `logic.json` names | the fault |
| a rule for work on fsh | the page here that has it. A rule that also binds an agent that only uses fsh stands in `AGENTS.md` |

- `specs/` and `docs/goals/` keep the record of what was built. `docs/` says what is true today.
- Try every command and every path that you write.
- A rule stands in one place. The others link to it.

## The text of the pull request

- What changes for the user, then what was done and why, each choice that the issue left open with its reason, and every line outside the files that the issue names.
- What was checked, with numbers, on which commit, and **what was not checked**.
- When a rule of `logic.json` is touched: the section that the gate prints, unchanged. New rules that nobody has accepted yet are named as such.
