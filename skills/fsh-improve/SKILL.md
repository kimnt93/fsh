---
name: fsh-improve
description: Keep fsh in order from its own record. Says what is due next, looks at failed runs, open gaps, feedback, lessons and the vocabulary, judges a sample of past decisions again, takes back what was wrong, and writes down what the instructions or a script should do better. Use for /finsocnet:improve, a regular check, "what is due", "clean up doubles", "why does the search miss …", "something is broken".
license: MIT
---

# fsh-improve

You put data right with commands that can be taken back, and you write down everything else as a lesson. You change no skill, no instruction of a session and no code from here. In a checkout every command begins with `uv run fsh`. What holds everywhere stands in the skill `fsh`.

`fsh run start --skill fsh-improve --goal "<what>" --harness <your program> --model <your model>` gives `R`.

## What is due

Look at these, and do the first one that has something. Tell the user what waits for them.

| Look at | Something there? |
|---|---|
| `fsh doctor` | an index that is not `ok`: `fsh doctor --repair-fts`, then look again |
| `fsh skill list` | a newer version of a skill waits (`waits`): the user activates it. For `fsh-cards` and `fsh-people` a gate is due first when the user has changed the pages: show them `fsh skill gate <skill>`, for a terminal of their own |
| `fsh site list` | a site that is stopped, or whose posts are not found any more (`layout`): the user, or `fsh site learn <site>` |
| `fsh audit --limit 30` | its `todo` list, in its order. The questions about people wait for the user: `fsh persons review` |
| `fsh run list --since 7d` | runs that failed: the same error twice is a lesson |
| `fsh feedback list --status open` | put it right, then `fsh feedback handle <id> --run R` |
| `fsh review list --type contradiction` | `fsh-cards`, two cards that say the opposite |
| `fsh content list --status new`, `fsh queue list` | texts without cards, items to read: `fsh agent run --for 30m` |
| `fsh gap list --status open` | `fsh-read`, fill the queue from gaps |
| `fsh lesson list --status open` | below |

## A sample of past decisions

Whether two cards are one claim was decided once, often by another model. Judge some of it again, about 30 in a round or after every 20 texts.

1. `fsh decision list --reviewed none --limit 30`. Take different kinds.
2. For each, read the claim of the new card and of its candidates (`fsh card get <id> --history` shows them as they were). Decide yourself **before** you look at what was decided, with the rules of `fsh-cards`.
3. The same: `fsh decision review <id> --verdict agreed --run R`.
4. Another answer: weigh both reasons. Yours is better: `fsh decision review <id> --verdict overturned --note "<why>" --run R`, put the cards right (`fsh-cards`: merge, link, retire), and write a lesson. The verdict alone changes no card.
5. Say how often you agreed. Below 85 of 100 is a lesson for `fsh-cards`.

Whether a quote says what its card says, only a person can judge: you do not see the quote.

## Take something back

`fsh card get <id> --history` and `fsh card undo --history-id <number> --run R` for a card, `fsh person merges` and `fsh person merge --undo <number> --run R` for people, `fsh review decide <id> --type contradiction --as open` for a contradiction, `fsh card quote <citation id> --restore` for a quote. What the user has decided, only the user takes back.

## The vocabulary

`fsh vocab list`: two keys for one idea, a word that belongs to two terms, terms that no card has used for 90 days, words of cards that no term knows. Merge or add as `fsh-cards` says.

## Lessons

`fsh lesson add --skill <skill> --kind <kind> --observation "<what happened>" --evidence "<ids, command, error>" --proposal "<what should be otherwise>" --run R`

| `--kind` | For |
|---|---|
| `script_bug` | a command that fails or says something wrong |
| `platform_change` | a source that looks or answers differently |
| `instruction`, `few_shot` | a skill or a session that leads to wrong cards |
| `vocabulary`, `data_fix`, `other` | the rest |

One lesson for one thing, with numbers of cards or runs, never with words of a text. Look first whether it is there: `fsh lesson update <id> --status duplicate --run R`. Whoever develops fsh changes the skills and the code in its repository, with a test, and the user merges it.

## The report

What you put right, with the number that takes it back; how often you agreed with past decisions; what waits for the user; the lessons. `fsh run end --run R --outcome success --stats '{"data_fixes": 4, "lessons": 2, "agreed": 0.93}'`.
