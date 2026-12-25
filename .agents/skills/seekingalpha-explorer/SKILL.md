---
name: seekingalpha-explorer
description: Closed. fsh does not read Seeking Alpha at the moment. Use this only to learn that the way is closed when the user or a queue item names Seeking Alpha; what is stored of it stays searchable with knowledge-search.
license: MIT
metadata:
  author: finsocnet
  version: "3.0.0"
  status: closed
---

# Seeking Alpha: closed

fsh does not read Seeking Alpha at the moment, and there is no other way to it here. Do not look for one. Tell the user that Seeking Alpha is closed, and set a queue item for it to `skipped` with that reason.

What is stored stays: `fsh kb content list --platform seekingalpha` shows it, `knowledge-search` finds and cites it, and `market-idea-miner` still mines it.
