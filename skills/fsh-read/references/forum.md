# Forums: `fsh read forum …`

| Command | Gives |
|---|---|
| `detect "<address>"` | the program that the forum runs on |
| `search "<words>" --host <host>` | threads |
| `list "<board>" [--enqueue --run R]` | the threads of a board |
| `profile "<page of a user>" --ingest --run R` | a user |
| `fetch "<thread>" [--max-pages 200] --ingest --run R` | all posts of a thread, each with its author |

- Known are Discourse, XenForo, vBulletin and phpBB; any other is read page by page. A forum that answers no plain request stays unread.
- `list` begins at the top each time. To go on, give the `next_cursor` of the answer with `--cursor`.
- A long journal of one trader over years is worth more than a hundred short threads.
