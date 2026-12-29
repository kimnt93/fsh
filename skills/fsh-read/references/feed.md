# Blogs, newsletters and news: `fsh read feed …`

| Command | Gives |
|---|---|
| `discover "<site>"` | the feeds that the site names |
| `profile "<feed>" --ingest --run R` | title and address of the feed |
| `list "<feed>" [--limit 100] [--since DAY] [--enqueue --save-cursor --run R]` | its entries, newest first |
| `fetch "<entry>" --feed "<feed>" --ingest --run R` | the text, when the feed holds all of it |

- `UNSUPPORTED` on `fetch`: the feed has only a summary. Read the page of the entry: `fsh read page fetch "<entry>" --ingest --run R`.
- An entry without an address is `<feed>#<id>`, as `list` shows it.
- `list … --enqueue --save-cursor` once a week keeps a blog up to date.
