# Podcasts: `fsh read podcast …`

| Command | Gives |
|---|---|
| `profile "<feed or Apple page>" --ingest --run R` | the show: title, author, address |
| `list "<feed or Apple page>" [--limit 100] [--since DAY] [--enqueue --save-cursor --run R]` | its episodes, newest first |
| `fetch "<feed>#<episode id>" --ingest --run R` | the episode as `list` names it |
| `transcribe <file or address of the recording>` | [recording](recording.md) |

- There is no `search`: Apple closes it to programs. Find the show with your own web search and give its feed, or its page `podcasts.apple.com/…/id<number>`.
- fsh takes the transcript that the feed offers. Without one the text is only the notes of the show: then read the [recording](recording.md), or look for a transcript on the site of the show.
- Hosts and guests that the feed names are entered by themselves. Names in a title are only a hint: skill `fsh-people`.
- A show that is only on Spotify is protected: note it and leave it.
