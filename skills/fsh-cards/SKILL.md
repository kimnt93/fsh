---
name: fsh-cards
description: Turn stored texts into Knowledge Cards and keep the cards right. Starts the locked session that reads a text and makes its cards, merges doubles, corrects or retires a card, takes back a wrong quote, settles contradictions between cards, and looks after the vocabulary. Use for "mine this", "make cards of …", "do we already have this rule", "these two are the same", "this quote is wrong".
license: MIT
---

# fsh-cards

A **Knowledge Card** is one claim about markets or the economy, in English and in a fixed form, with a quote for everybody who said it. One idea is one card, however many people say it. In a checkout every command begins with `uv run fsh`. What holds everywhere stands in the skill `fsh`.

## Make cards of a text

You do not see the text, so you do not make its cards by hand. A locked session does: an agent program that has the tools of fsh and nothing else, no shell, no files, no web.

1. `fsh run start --skill fsh-cards --goal "cards of <content id>" --harness <your program> --model <your model>` gives `R`.
2. Which texts wait: `fsh content list --status new`. One with the status `metadata_only` has only its title so far: fetch it first (`fsh-read`).
3. `fsh agent cards <content id> --run R`. The answer has `items`, the cards stored, and `stopped`: null, or the code of what ended it early. The same command goes on where it stopped. The session finds the language, gives the English of a foreign text, compares each card with the store and decides whether it is new.
4. Several texts, while nobody watches: `fsh agent run --for 30m`.
5. `fsh embed sync` lets the search by meaning find the new cards.
6. Look at what came: `fsh card list`, `fsh card get <id> --citations`. Many texts give no card at all; that is a result.
7. New people in it: skill `fsh-people`. Somebody with five cards or more is ready for a rulebook: skill `fsh-answer`.
8. `fsh run end --run R --outcome success --stats '{"texts": 2, "cards_new": 9, "cards_merged": 4}'`.

| The answer says | Do |
|---|---|
| `AGENT_MISSING`, `AGENT_REFUSED` | no program is chosen, or it cannot be locked. The user chooses one: `fsh agent check`, `fsh agent use <program>` |
| `CONFLICT` | another run has this text, until the time in the message |
| a warning that newer pages wait | the sessions follow the version of their instructions that is active. Only the user changes that, with `fsh skill activate fsh-cards`, or a gate that has passed |
| `stopped` twice at the same place | `fsh content fail <id> --error "<code>" --run R` after `fsh content claim <id> --run R`, and tell the user |

A person can write a card by hand, in their own terminal, with `fsh card validate`, `candidates` and `commit`: [the fields](references/card_format.md), [the form of a claim](references/claim_grammar.md), [examples](references/examples.md), [same, refines or new](references/deciding.md).

## Put a card right

Work from the claim, the conditions, the numbers and who said it. Each change needs a reason, is kept in the history, and can be taken back.

| What is wrong | Command (each with `--run R`) |
|---|---|
| two cards are one claim | `fsh card merge --from <id> --into <id> --reason "<why>"`: the citations go along |
| a field is wrong: category, horizon, terms, notes | `fsh card update <id> --file change.json --reason "<why>"` |
| the card is no claim, or nothing one can use | `fsh card retire <id> --reason "<why>"` |
| two cards belong together, or do not | `fsh card link --from <id> --to <id> --relation related\|contradicts\|prerequisite\|example_of\|refines --reason "<why>"`, `fsh card unlink …` |
| the wrong speaker | `fsh citation attribute <citation id> --person <id> --role <role> --confidence 0.9` |
| the user says that a quote is not in the source, or not about this | `fsh card quote <citation id> --withdraw --reason "<why>"`. When the last living quote goes, the card is suspended |
| the quote stands on the wrong side, or its evidence is another one | `fsh card quote <citation id> --stance supports\|refines\|disputes`, or `--evidence anecdotal\|claimed\|backtested\|audited`, with `--reason` |
| your own change was wrong | `fsh card get <id> --history`, then `fsh card undo --history-id <number>` |

You do not see the quote, so a doubt about its words goes to the user: `fsh card get <id> --citations` shows it to them. When two cards are the same and when not: [the rules](references/deciding.md). Same topic is never enough, and when in doubt they are `related`: a missed merge is cheap, a wrong one loses knowledge. What the user has decided in a terminal, only the user changes.

fsh keeps for each card the strongest evidence of its living quotes. There is nothing to raise by hand.

## Two cards that say the opposite

`fsh review list --type contradiction` shows the open ones. Each lowers the support of both cards. Read both claims with their conditions, then `fsh review decide <id> --type contradiction --reason "<why>" --run R` with

- `--as explained --when-a "<condition>" --when-b "<condition>"`: both hold, each under its own condition. Only when the cards name these conditions; they are written on the cards.
- `--as withdrawn`: it is no contradiction. Another subject, another horizon, or a wrong reading.
- nothing, when the cards do not settle it. That is a result, too: after 14 days it becomes a gap that steers what is read next.
- `--as open` takes back what was decided too early.

## The vocabulary

Cards find each other by their terms, so one idea has one key.

- `fsh vocab lookup "<phrase>"` first, always. Then a new word for a known idea is an alias: `fsh vocab update`.
- A new idea: `fsh vocab add --file terms.json --run R` with `term`, `label`, `facet`, `aliases`, `broader`, `definition`. Never a near double such as `ema10` beside `ema_10`.
- Two keys for one idea: `fsh vocab merge --from <key> --into <key> --run R`.
