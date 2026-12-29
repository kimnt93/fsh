---
description: "Show the fsh knowledge base status"
argument-hint: ""
---

fsh lives in `$FINSOCNET_HOME` (run every command with `uv run --project $FINSOCNET_HOME …`).

Run `uv run --project $FINSOCNET_HOME fsh stats` and `uv run --project $FINSOCNET_HOME fsh gap list --status open --limit 5`, then give a short table: people, sources, texts by status, cards, citations, the ten people with the most cards, open gaps, the queue by status. Name what is stuck (texts `processing`, items `in_progress`). For anything else read `$FINSOCNET_HOME/skills/fsh/SKILL.md`: it says which skill does what.
