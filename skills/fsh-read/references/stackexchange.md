# Stack Exchange and Stack Overflow: `fsh read stackexchange …`

| Command | Gives |
|---|---|
| `search "<words>" [--site quant] [--tagged t1;t2] [--accepted] [--limit 50]` | questions, the most voted first |
| `list <tag or user number> --site quant [--kind questions\|answers] [--enqueue --save-cursor --run R]` | the questions of a tag or a user; with `--save-cursor` by age |
| `profile <user number> --site quant --ingest --run R` | the user |
| `fetch "<address of the question>" [--comments] --ingest --run R` | the question with all its answers |

- For finance: `quant`, `money`, `economics`, `stats`, `datascience`, `stackoverflow`. There are about 180 sites in all.
- At most 300 requests a day. An answer with its method and its data is good evidence.
