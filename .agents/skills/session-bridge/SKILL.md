---
name: session-bridge
description: Closed. No agent and no script takes a login from another browser or computer. Read this only to learn that the way is closed. The user brings a login alone, with `fsh site import`.
license: MIT
metadata:
  author: finsocnet
  version: "3.1.0"
  status: closed
---

# Session transfer: closed

The old transfer of a whole browser session is gone: its bundles, its keys and its way over the network. No agent and no script takes a login from anywhere.

The user brings the login of one site alone, with `fsh site import <site>` in a terminal of their own (`docs/sessions.md`). You cannot type that command for them: it refuses below an agent program. Never ask for a cookie, a token, a password or the export file, and never read such a file. When a site wants a login, tell the user and stop there. `fsh browser doctor` names what the earlier ways left on this computer; only the user deletes it.
