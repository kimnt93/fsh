# Any other open page: `fsh read page …`

| Command | Gives |
|---|---|
| `fetch "<address>" --ingest --run R` | the text of the page; a PDF goes to [document](document.md) by itself |
| `discover "<address>"` | what the page leads to: feeds, documents, recordings, other pages |

- For an unknown site: `discover` first. A feed is the better way to follow it ([feed](feed.md)); there is no `list` here.
- No script of the page runs. A page that shows nothing without them is refused (`UNSUPPORTED`): say that it was not readable.
- One request every five seconds, at most 200 a day for each host. `URL_REFUSED`: a site with a warning, a page that robots.txt closes, or no public address. Leave it, and say why.
- A page behind a payment is noted as that, never pieced together from other places.
