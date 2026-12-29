---
name: fsh-answer
description: Answer what needs more than one search in fsh. Shows, writes or renews somebody's rulebook (how they screen, enter, manage, size and exit, each rule with its cards), compares people side by side, lays out both sides of a dispute, and shows how an opinion has changed over time. Use for "show me the strategy of …", "compare A and B on stops", "who disagrees about …", "what did they think before".
license: MIT
---

# fsh-answer

Everything here comes from cards. In a checkout every command begins with `uv run fsh`. What holds everywhere, and how to answer a single question, stands in the skill `fsh`.

## Whom do you mean

`fsh person candidates --name "<name>"` gives the id. When several fit, ask the user; an equal name is no proof. `fsh person list` shows who is there, with their number of cards.

## Show somebody's strategy

1. `fsh rulebook get <person> --render markdown`, or one part with `--category`: `overview`, `setup_and_screening`, `entry_and_execution`, `trade_management`, `risk_and_sizing`, `psychology_and_review`, `checklists`.
2. Show the overview first, then what was asked. Leave the card numbers in, so that "why?" has an answer: `fsh card get <id> --citations --why`.
3. There is none, or cards are newer than it, or it says that it repeats words of a text and shows you nothing: write it anew.

## Write a rulebook

With five cards or more. [One row as an example](references/rulebook.md).

1. `fsh run start --skill fsh-answer --goal "rulebook of <person>" --harness <your program> --model <your model>` gives `R`.
2. `fsh person cards <person>`: their cards by category, with the numbers of each and the contradictions.
3. One row for each category that has cards: a title, a summary of one or two sentences, numbered rules in the order of the person's own work (find, enter, manage, exit, risk, review), and behind each rule its cards: `(cards 41, 58)`.
4. An `overview`: style, markets, horizon, what their edge is, in five to ten lines. `checklists` only from the rules: before the open, at the entry, in the trade, at the end of the day.
5. `fsh rulebook upsert --file rulebook.json --run R`. A row is refused when a card is not active or not from this person, or when it holds a time such as `[12:40]`.
6. `fsh run end --run R --outcome success --stats '{"categories": 5, "rules": 22}'`.

No rule without a card. What is missing is a gap (`fsh gap add`), nothing to fill from what you know. Say so when two of their own cards contradict each other, and when they have changed their mind. Keep their numbers. Never make a folder or a skill for a person.

## Compare people

1. The same category of each rulebook, and a card search with their ids under `person_id` in the Query Card, for what is in no rulebook yet.
2. A table: aspects as rows (trigger, stop, size, exit), people as columns, in each cell the rule in a few words with its cards.
3. Three to five sentences: where they agree, where they differ, and what contradicts.

An empty cell says "nothing in the store", not "they do not do that".

## Both sides of a dispute

1. `fsh card search` for the claim, then `fsh card get <id> --links --why` for the cards with `support.against` above 0. `fsh review list --type contradiction` names the pairs that are open.
2. `fsh graph card:<id> --depth 2` shows who stands on which side.
3. Give each side with its people, its evidence and its conditions. When both hold under different conditions, say which. Do not name a winner by counting heads: `support` says how well the store backs a claim, not whether it is true.

## How an opinion has changed

`fsh timeline person:<id>`, or `card:`, `term:`: the support month by month. `fsh card get <id> --as-of <day>` shows a card as it stood then. `fsh graph <node> --from <day> --to <day>` takes one span. Give the day of the text, not the day on which fsh read it, and say from how many texts the picture is made.
