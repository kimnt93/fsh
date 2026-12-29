---
description: "List the skills of fsh and the version that the sessions follow"
argument-hint: ""
---

fsh lives in `$FINSOCNET_HOME` (run every command with `uv run --project $FINSOCNET_HOME …`).

Run `uv run --project $FINSOCNET_HOME fsh skill list`. Show each skill with what it is for, and for those whose instructions a session follows the active version. When a newer one waits, tell the user that only they activate it: `fsh skill activate <skill>`, in a terminal of their own.
