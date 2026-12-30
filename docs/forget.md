# Forgetting a text or a person

fsh deletes nothing by itself. When somebody asks you to remove a text, or everything about them, there is one command for it. Only you can give it, in a terminal:

```bash
fsh forget content:web:1a2b3c        # one text
fsh forget person:tom-dante          # a person, with their own texts and accounts
```

It first shows what goes, what stays and which backups hold a copy. Then it asks you to type the same id again. No option, setting, pipe or file takes the place of that, and no agent can give the command. There is no undo.

## What goes

| | |
|---|---|
| **A text** | its row, segments, translations, quotes, vectors, seen items, queue items and files, and the same text under other addresses |
| **A person** | the records of the person and of everybody merged into them, names, accounts, links, pictures, rulebooks and decisions about them; their own sources; the texts of which nobody else is the author; what they wrote in threads of others (the part stays, empty) |
| **A mistake of the gate** | the row that `fsh skill gate` kept of a card or a question from the text, or about the person, with the key that you gave. The gate has counted its name for that changed version, and this count stays: it is a random number and leads back to nothing. When you name the same mistake again, it counts as another one |
| **A card of a sample** | leaves its sample with all answers about it, so [the count of the last 100 judged cards](improving.md#what-forget-does-to-the-count) changes. That alone neither stops a version nor lets a stopped one go on |
| **A card without a quote then** | is suspended: it is in no search and no answer. Its claim, written by an agent in its own words, goes too, and so do its history and its decisions |
| **Words** | a word that was in the text and is in no other text, person or source is replaced by `…` wherever an agent has written it: notes, runs, lessons, questions, vocabulary, other cards. In a small database that can be an ordinary word |

After that fsh writes the database file anew and searches its bytes for the ids, the names and the longest of those words. On a [server](configuration.md#postgresql) it writes the tables anew (`VACUUM FULL`) and searches every row, the word index and the statistics that the server keeps. It says "forgotten" only when none is left. A server keeps deleted rows as long as another transaction is open that might still see them, also one of dth or hph, or in another database of that server; fsh waits ten seconds for it, then says that it is not finished. This needs free space of twice the database and some minutes on a large one, and other writing commands wait.

**It stops in the middle** (a full disk, a crash, another process that reads the database): either nothing has changed, or the text is out of every table and the same command finishes the rest. Until then the answer says that it is not finished.

## Not read again

A mark stays behind, so that no reader, queue, search result or agent brings the text, the account or the person back: `GONE`. Somebody else with the same name can be stored: they need an account or an id of their own, and get the next free id.

The mark is a number calculated from the id, address, account or name with a slow function (scrypt) and a random value of this database. Nobody can read a name in it. But whoever has the whole file can try a name that they guess, about 100 a second, and see whether it was forgotten. Without that nobody could recognise the text either ([ADR-012](../specs/README.md#adr-012--one-command-forgets-and-only-the-user-gives-it-accepted-plan-v2-issue-1)).

## What it cannot reach

- **Backups.** The answer lists those in `backups/` and beside the database that still hold it. Delete them yourself, or keep them and know it. Do not restore one without giving the command again.
- **On a server** everything outside of the database itself: its write-ahead log and an archive of it, a replica that is behind, a `pg_dump` or another backup, and its log when it writes statements into it (`log_statement`, or the statement of an error, `log_min_error_statement`). There the words stand until the server or you delete that. fsh cannot look there and says nothing about it. `CHECKPOINT`, and the next writing, let the server use its own log anew; archives and backups you delete yourself.
- **Copies elsewhere:** an old home folder, another computer, what you sent to somebody.
- **Files that agents and readers wrote** in the home folder (`work`, `raw`, `records`, …): listed, not changed.
- **What others have written**, also when it names the person or repeats the words. The answer lists the texts that name them; `fsh forget content:<id>` takes one away.
- **The disk** may keep old blocks of a file until it writes over them. An encrypted disk helps, fsh cannot.
- **Words of one or two letters and numbers** in what agents wrote.
