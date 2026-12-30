# What "explore …" means, step by step

Each one ends with the numbers of `fsh audit` before and after, with what was listed, read and turned into cards, with what is closed (source and code), what is in the queue, and your doubts. Never report a number that no command gave you.

## A channel, a newsletter, a podcast, a feed

`profile --ingest` → who owns it (`fsh-people`) → `list --catalog --enqueue --save-cursor` → order the inventory by what teaches something and by what many have read → `fetch --ingest` the ten best → `fsh agent cards` for each → the rest stays in the queue. No transcript: note why, and go on.

## A list of people, "find 20 new people on …"

Skill `fsh-people`, one person after the other.

## Books

1. fsh loads no books. The user gives you a file, or the author or publisher offers an open one on their own page.
2. `fsh read document fetch <file> --ingest --run R`. Without a file: enter the record ([papers and books](papers.md)), and say that there is no text.
3. `fsh agent cards <content id>` again and again, until `stopped` is null: a long book takes several sessions. Without the whole text a book gives no card.
4. Link the book to its author, and put the people and books that it names into the queue with `--origin citation`.

## Papers

`fsh read arxiv search` or `fsh read openalex search` → choose by the abstract → `fetch … --pdf --ingest` → run the command under `read_whole_text`, which reads the **whole** text into the same paper → cards. The authors get records when they belong here. A repository beside it: [github](github.md).

## Executives, central bankers, regulators

What they said themselves: speeches, testimony, letters, interviews, on the site of the institution. Cards only from those texts.

## One episode or article from somebody unknown

Read it, then see who speaks: the title, the notes of the show, the page about the author. When they belong here, go on with `fsh-people` at their own page.

## When is it done

| What | Done when |
|---|---|
| a source | its whole inventory is listed, or the cap is reported; the best texts are read and have cards; the rest is in the queue |
| a book, a paper, an episode | the whole text was read, and each part gave cards or a reason why not |
| a person | `fsh person coverage` shows no gap, or each one is accounted for |
