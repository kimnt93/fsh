# How well a card is supported

Every card shows a number from 0 to 100, its **support**: how well *this store* backs the claim. It can rise and fall.

It does not say whether the claim is true. Ten people can repeat the same mistake, and fsh has read only what you let it read. Compare two cards with it, see what is disputed, then read the quotes.

```bash
fsh card get 40                        # "support": {"value": 75, "for": 20, "against": 0, "people_for": 2, "people_against": 0}
fsh card get 40 --as-of 2026-03-01     # the number of that day, from what the store knew on that day (UTC)
fsh card get 40 --why                  # the chain of every quote, and what it counts
```

## The number

`value = 100 × (10 + F) / (20 + F + A)`, rounded down. `F` adds up the weights of the people for the claim, `A` of those against it.

| | |
|---|---|
| One person claims it, once or in five shows | 66 |
| A second one agrees | 75 |
| Ten people | 91 |
| One for, one against | 50 |

**Weight.** Each quote has its own evidence: anecdotal 5, claimed 10, backtested 20, audited 30. With age it counts less, rounded down again:

| Kind of card | Full weight | Then |
|---|---|---|
| `definition`, `mechanism`, `metric` | always | |
| `rule`, `setup`, `practice` | until day 1,095 | 50 % |
| `observation` | until day 90 | 50 % until day 365, then 20 % |

**A person counts once**, on the side of their newest statement (of one day: the one stored later), with the strongest statement they made on that side. Two records that were merged are one person; two records of one person count twice until somebody [merges them](persons.md). Everybody of whom it is not settled who they are, or whether they speak there at all, counts together as **one** person: nobody knows that five unnamed voices are five people.

**The speaker of a quote is a claim** of the agent who stored it. They count by name once it is settled that they speak in the text, or in all of its source ([matching](persons.md#matching)); a question about the text itself goes before its source. Until then the quote counts with the unnamed. So it is, too, with quotes from an older database whose link was never recorded. `--why` shows for each quote the state of the `link` and by what it was `settled_by`: `proof`, `owner` (you decided it), `agent` (an agent did) or `not recorded` (the link is confirmed and nothing says why: it is older than the reviews, or it was found while a card was stored).

**Against** are the people who dispute the claim (decision `disputes`), and those who support a card with an *open* contradiction to it.

**Its day.** A quote counts from the day it was stored, and its age from the day it was said. When the source gives only a month or a year, that is the last day of it; without a day, or with one that is still to come, the day it was stored.

## A past day keeps its answer

Nothing is overwritten: a quote that is taken back, a corrected evidence level, a decision about a contradiction, each holds from its own day on. So `--as-of` gives the same answer next year. Two things may change it, on purpose: a merge (of cards or people) and [`fsh forget`](forget.md).

## Quotes

```bash
fsh card quote 812 --withdraw --reason "it is about another trade" --run R    # from today on it counts no more
fsh card quote 812 --restore --reason "it was right" --run R
fsh card quote 812 --evidence backtested --reason "the text shows the test" --run R
fsh card quote 812 --stance disputes --reason "it warns of this" --run R
```

The number of the quote is the `citation_id` in `card get --why`. A card whose last quote is taken back or forgotten has no number and is **suspended**: no search finds it. It comes back with a live quote. `fsh audit` counts active cards without a live quote; that must be 0.

Quotes that were stored before this existed (migration `013`) weigh at most as "claimed", because nobody had judged the quote itself, only the card.

## The evidence that a card shows

`evidence_level` of a card is the strongest evidence that a quote for it has brought, whichever text was read first. A quote stored as `same` or `refines`, a merge and a corrected quote raise it; `fsh search --evidence-min backtested` then finds the card. A quote *against* the claim does not raise it, nor one that is taken back, nor the same place of a text said again. Nothing lowers it by itself: when the strong quote is taken back later, the level stays.

`fsh card undo --history-id <n> --run R` gives the level back that the card had before, with whatever else the same step changed: other words for it, conditions, numbers, notes. It does **not** remove the quote, and the support stays as it is. While the strong quote stands, the next quote for this card raises it again; `fsh card quote <citation> --withdraw` takes the quote itself back.

Older versions of fsh raised a card only when the agent asked for it. `fsh audit` counts the cards that still show too little (`evidence_too_low`) and changes none. For each: read the quote, then `fsh card update <id> --file patch.json --reason "…" --run R` with `{"evidence_level_upgrade": "backtested"}` in the file.

## Contradictions

Two cards that say the opposite have a contradiction with a number and a state:

| | Lowers the support | Means |
|---|---|---|
| `open` | of both cards | nobody has looked yet |
| `explained` | no | both are right, each under its own condition, which is written on its card |
| `withdrawn` | no | it was none |

```bash
fsh review list --type contradiction
fsh review decide 7 --type contradiction --as explained --when-a "in calm markets" --when-b "on days with news" --reason "…" --run R
fsh review decide 7 --type contradiction --as withdrawn --reason "…" --run R
fsh review decide 7 --type contradiction --as open --reason "…" --run R        # it was decided too early
```

It moves from open to explained or withdrawn, and back to open; opening it again takes the two conditions off the cards. An agent may decide. What you decide yourself in a terminal, only you change. After 14 open days it becomes a gap, a question that steers what is read next (`fsh gap list`).

Cards with a contradiction that stands cannot be merged. When one of the two is merged into a third card, the contradiction goes with it. When one is suspended, nobody stands behind it any more, so it lowers nothing. When one is retired, the people who said it still count.

## What it does not do

- It is worked out whenever somebody reads it and stored nowhere, so it cannot be out of date.
- `evidence_level` of a card is another thing (above): the support uses the evidence of each quote. So is `attribution_confidence` of a quote, how sure it is who speaks.
- `kb decision review --verdict overturned` marks a decision as wrong. It changes no quote: withdraw the quote, or undo the merge.

Rules `CNF-R1` to `CNF-R7` in `logic.json`; the reasons in [ADR-013](../specs/README.md#adr-013--support-is-worked-out-when-it-is-read-and-is-no-measure-of-truth-accepted-plan-v2-issue-1).
