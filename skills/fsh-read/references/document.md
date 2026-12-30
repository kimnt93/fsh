# Files: `fsh read document …`

| Command | Gives |
|---|---|
| `fetch <path or address> [--source-id <id>] [--title T] [--author A] [--ocr auto\|force\|off] --ingest --run R` | PDF, EPUB, DOCX, HTML, Markdown, text, or a recording ([recording](recording.md)) |
| `scan [--dir data/inbox/documents] --ingest --run R` | every new file of that folder; what is done moves to `done/` |

- What an address leads to is found from the file itself: the address needs no ending. What nobody can tell is refused.
- A paper or a book whose record is stored: add `--source-id <id>` with its id, such as `arxiv:0904.1500`. The text joins the record, and title, authors and day of the record stay. A PDF at arxiv.org finds its paper alone.
- Each page or paragraph is a piece that a card can cite. A long book is fine.
- Pages that are pictures need the extra `ocr` and the program `tesseract`; the answer says so. Installing is the user's choice.
- A file is not trusted: fsh reads it in a process of its own, with a limit of time and memory. One that is broken, locked with a password or too large is refused with one sentence. Tell the user, and try no other tool on it.
