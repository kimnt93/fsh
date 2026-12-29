# Changing a skill for users

`skills/` holds six skills. An agent of the user reads them from a copy that `fsh install` made; a locked session reads the pages in `session/` out of the database, in the version that the user has activated.

| You change | What it changes | What it needs |
|---|---|---|
| `SKILL.md`, `references/` | what an agent with a shell does with fsh | the tests; every command in it exists |
| `session/*.md` of `fsh-read`, `fsh-cards`, `fsh-people` | what a session does with a stranger's text, so every card made from then on | the tests, the golden sets of `evals/` before and after, and later the yes of each user |
| `sites/*.md` | how a session finds its way on one site | the tests in `tests/agent/` and `tests/browser/` |

## The steps

1. **Start from a lesson or a failed case**, not from taste: `fsh lesson list`, or a case that you add to `evals/` first. A case that is there is not changed to fit.
2. Work on a branch, `self-improve/<date>-<topic>` when it comes from a lesson.
3. For a page of a session, measure before: `fsh eval prepare <suite> --out <folder>`, answer the cases with the old page, `fsh eval score`. Keep the numbers.
4. Change one thing. Prefer to take away a sentence over adding one. The names and descriptions of the six skills together stay below 3,000 characters: every agent program loads them in every chat.
5. Measure again in the same way. A page that got worse in one suite is not better because another one improved; say both in the pull request.
6. `uv run pytest tests/unit/test_skill_folders.py tests/unit/test_repo_invariants.py tests/agent`.
7. The pull request names the lesson, the numbers before and after, and that users get the page only when they activate it. Its author does not merge it.

## How it reaches a user

After an update the next command of the user stores the new pages as a new version and leaves the old one active. `fsh skill list` says that one waits, `fsh skill show <skill> --version <n>` shows it, `fsh skill activate <skill>` in a terminal of the user turns it on, and `fsh skill activate <skill> --version <old>` back. Every card names the version that made it. No agent can activate one, and no file on the disk changes a session.

## What does not belong into a skill

- A new skill. Find the one of the six whose question it answers; a page in `references/` is loaded only when it is needed.
- A rule that code can hold. A page asks, a check refuses.
- Names, texts, quotes or addresses of real people; an example is invented or taken from `evals/`.
