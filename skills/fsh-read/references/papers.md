# Papers and books

| Command | Gives |
|---|---|
| `fsh read openalex search "<words>" [--since YYYY-MM-DD] [--limit 25]` | papers; `semanticscholar` instead of `openalex` asks the other register, which often says "slow down" |
| `fsh read openalex profile "<name or number of an author>" --ingest --run R` | a scholar with their number at OpenAlex |
| `fsh read openalex fetch "<DOI, SSRN address or number>" [--pdf] --ingest --run R` | title, authors and abstract; with `--pdf` the answer holds under `read_whole_text` the command that reads the whole paper, when an open PDF is known |
| `fsh read crossref search "<title or author>" [--author A] [--since DAY]` | books |
| `fsh read openlibrary fetch <ISBN> --ingest --run R`, `fsh read crossref fetch <DOI> --ingest --run R` | the record of a book: title, authors, publisher, year. Never its text |
| `fsh read wikidata fetch Q<number> --ingest --run R` | the numbers and places of a person there |

- The whole text joins the paper by its id: `fsh read document fetch "<address of the PDF>" --source-id <id> --ingest --run R`, which is the command of `--pdf`. `<id>` is the one that `fetch` gave, such as `paper:doi:…`. Without `--source-id` the file is a second text without the authors.
- Cards are made of the whole text. With the abstract alone they are `claimed` at best, and a note says so.
- fsh loads no books. The user gives you a file, or the author or publisher offers one on their own page ([document](document.md)). A record alone gives no card.
- SSRN shows its papers seldom to a program: look for the paper on the author's own page.
- A paper that tests a claim with data and method is `backtested` evidence.
