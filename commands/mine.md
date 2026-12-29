---
description: "Make knowledge cards of one stored text"
argument-hint: "<content id>"
---

fsh lives in `$FINSOCNET_HOME` (run every command with `uv run --project $FINSOCNET_HOME …`).

Read `$FINSOCNET_HOME/skills/fsh-cards/SKILL.md` and make the cards of the stored text `$ARGUMENTS`: `uv run --project $FINSOCNET_HOME fsh agent cards $ARGUMENTS`. A locked session reads it; you get the numbers. Then show the cards that came. When it is an address and no id, store it first as `$FINSOCNET_HOME/skills/fsh-read/SKILL.md` says.
