---
description: "Show a person: profile, aliases, appearances, stats"
argument-hint: "<person id or name>"
---

fsh lives in `$FINSOCNET_HOME` (run every command with `uv run --project $FINSOCNET_HOME …`).

Without an id: `uv run --project $FINSOCNET_HOME fsh person candidates --name "$ARGUMENTS"`; an equal name is no proof, so ask when several fit. Then `uv run --project $FINSOCNET_HOME fsh person get <id>` and `uv run --project $FINSOCNET_HOME fsh person cards <id> --short`. Show the names and accounts, where they appear, the number of cards by category, and what still waits for the user. More: `$FINSOCNET_HOME/skills/fsh-people/SKILL.md`.
