# arXiv: `fsh read arxiv …`

| Command | Gives |
|---|---|
| `search "<words>" [--has-code] [--limit 20]` | papers |
| `trending [--limit 10] [--has-code]` | what is talked about today |
| `fetch <number or address> [--pdf] --ingest --run R` | title, authors, day and abstract; `--pdf` names the command that reads the whole paper |

- The abstract is for choosing. Cards are made of the whole text: `fsh read document fetch "https://arxiv.org/pdf/<number>" --ingest --run R`.
- More papers: `fsh read openalex search` ([papers and books](papers.md)). The [finance categories of arXiv](qfin_categories.md) help with the words.
- A paper with code: put its repository into the queue ([github](github.md)).
