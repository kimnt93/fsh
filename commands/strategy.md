---
description: "Load a person's rulebook"
argument-hint: "<person> [category] [--rebuild]"
---

fsh lives in `$FINSOCNET_HOME` (run every command with `uv run --project $FINSOCNET_HOME …`).

Read `$FINSOCNET_HOME/skills/fsh-answer/SKILL.md` and do its part "Show somebody's strategy" for: $ARGUMENTS
`uv run --project $FINSOCNET_HOME fsh rulebook get <person> --render markdown`, or one part with `--category`. With `--rebuild` first do its part "Write a rulebook". Never invent a rule: each one shows its card numbers.
