# Files: `fsh read document …`

| Command | Gives |
|---|---|
| `fetch <path or address> [--title T] [--author A] [--ocr auto\|force\|off] --ingest --run R` | PDF, EPUB, DOCX, HTML, Markdown, text, or a recording ([recording](recording.md)) |
| `scan [--dir data/inbox/documents] --ingest --run R` | every new file of that folder; what is done moves to `done/` |

- Each page or paragraph is a piece that a card can cite. A long book is fine.
- Pages that are pictures need the extra `ocr` and the program `tesseract`; the answer says so. Installing is the user's choice.
- A file is not trusted: fsh reads it in a process of its own, with a limit of time and memory. One that is broken, locked with a password or too large is refused with one sentence. Tell the user, and try no other tool on it.
