# Bluesky: `fsh read bluesky …`

| Command | Gives |
|---|---|
| `profile <handle> --ingest --run R` | the account |
| `list <handle> [--limit 100] [--enqueue --save-cursor --run R]` | its posts |
| `fetch "<address of a post>" --ingest --run R` | the thread of the author, with up to 100 replies |

There is no `search` without a login: find the handle with your own web search. A post that carries an older day than the ones already taken is not seen as new.
