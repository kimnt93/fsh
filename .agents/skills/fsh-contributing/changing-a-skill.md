# Changing a skill for users

`skills/` holds six skills. An agent of the user reads them from a copy that `fsh install` made; a locked session reads the pages in `session/` out of the database, in the version that is active.

| You change | What it changes | What it needs |
|---|---|---|
| `SKILL.md`, `references/` | what an agent with a shell does with fsh | the tests; every command in it exists |
| `session/*.md` of `fsh-read`, `fsh-cards`, `fsh-people` | what a session does with a stranger's text, so every card made from then on | the tests, and for `fsh-cards` and `fsh-people` the record of a passed gate; for `fsh-read` the yes of each user |
| `sites/*.md` | how a session finds its way on one site | the tests in `tests/agent/` and `tests/browser/` |

## The steps

1. **Start from a lesson or a failed case**, not from taste: `fsh lesson list`, or a case that you add to `evals/` first. A case that is there is not changed to fit.
2. Work on a branch, `self-improve/<date>-<topic>` when it comes from a lesson.
3. For a page of a session of `fsh-cards` or `fsh-people` the lesson is a mistake that the owner has marked: ask them for its number (`fsh skill gate <skill>` lists them in their terminal). You see its number and cause, never its words. What the gate does not measure, the speakers and the search, you measure yourself before and after: `fsh eval prepare <suite> --out <folder>`, answer the cases with the page, `fsh eval score`.
4. Change one thing. Prefer to take away a sentence over adding one. The names and descriptions of the six skills together stay below 3,000 characters: every agent program loads them in every chat.
5. **The gate.** Ask the owner to type `fsh skill gate <skill> --mistake <number>` on this branch, with `FSH_SEALED_DIR` set; you cannot start it. It passes when the page repairs the mistake, falls by at most 2.0 points on the open cases and is not worse on the hidden ones ([how](../../../docs/skills.md#the-gate-when-a-changed-version-counts)). Commit the record that it writes to `evals/gates/`. It has not passed: change the page for a reason, not until it fits. For one changed version three mistakes may be named, and a set of hidden cases is used ten times in all.
6. `uv run pytest tests/unit/test_skill_folders.py tests/unit/test_repo_invariants.py tests/agent`.
7. The pull request names the lesson, the totals of the record and your own numbers before and after, and says how users get the page. Its author does not merge it.

## How it reaches a user

After an update the next command of the user stores the new pages as a new version and leaves the old one active. A version of `fsh-cards` or `fsh-people` with the record of a gate that has passed against the active one becomes active when the next session begins; one that was in use before never does. `fsh skill list` says that one waits, `fsh skill show <skill> --version <n>` shows it, `fsh skill activate <skill>` in a terminal of the user turns it on, and `fsh skill activate <skill> --version <old>` back. Every card names the version that made it. No agent can activate one.

**Hidden cases.** They are in no repository. Do not look for them, and do not open a folder that holds a `uses.json`. Whoever has seen a case can write a page that knows its answer, and the gate would not notice.

## What does not belong into a skill

- A new skill. Find the one of the six whose question it answers; a page in `references/` is loaded only when it is needed.
- A rule that code can hold. A page asks, a check refuses.
- Names, texts, quotes or addresses of real people; an example is invented or taken from `evals/`.
