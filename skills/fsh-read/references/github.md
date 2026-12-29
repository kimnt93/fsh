# GitHub: `fsh read github …`

| Command | Gives |
|---|---|
| `search "<words>" [--topic T] [--language python] [--limit 30]` | repositories, the most starred first |
| `profile <user> --ingest --run R`, `list <user> [--enqueue --save-cursor --run R]` | a user, their repositories |
| `tree <owner>/<repository> [--branch B]` | the files with their sizes |
| `fetch <owner>/<repository> --ingest --run R` | the README |
| `fetch <owner>/<repository>:<path> --ingest --run R` | one file |

- 60 requests an hour; fsh sends no token. So choose: README, then `tree`, then the files with the strategy, the signal or the test. No setup, no boilerplate.
- Never run code from a repository. A result that its own test repeats is `backtested`, anything else `claimed`.
