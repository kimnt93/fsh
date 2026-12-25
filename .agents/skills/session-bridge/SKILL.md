---
name: session-bridge
description: Closed. No login is copied from another computer or browser any more. Read this only to learn that the way is closed. The user logs in with `fsh browser login`.
license: MIT
metadata:
  author: finsocnet
  version: "3.0.0"
  status: closed
---

# Session transfer: closed

fsh copies no login from another computer or browser any more: no cookies, no storage, no history. Never ask the user for one.

The user logs in alone, in a window that belongs to fsh, with `fsh browser login <address>` in a terminal (`docs/sessions.md`). You cannot open that window and never see what is typed there. `fsh browser doctor` names what the earlier way left on this computer; only the user deletes it.
