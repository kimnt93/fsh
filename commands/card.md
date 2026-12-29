---
description: "Show one knowledge card with citations and links"
argument-hint: "<card id>"
---

fsh lives in `$FINSOCNET_HOME` (run every command with `uv run --project $FINSOCNET_HOME …`).

Run `uv run --project $FINSOCNET_HOME fsh card get $ARGUMENTS --citations --links --history` and show the claim, its conditions, who said it (with role), the evidence, the address of each source, and the related and contradicting cards. You see no quote: say that the user sees them with the same command in their own terminal, or in `fsh dashboard`.
