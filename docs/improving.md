# Are the cards right?

Agents write the cards. fsh draws some of them by chance, you say whether they are right, and what follows from that is fixed: a version of the instructions that is wrong too often stops, and what it has made can be taken back in one step. Migration `022` brings the tables; `fsh kb migrate` adds them to an older store.

```bash
fsh improve status        # how many were right, by version and month; versions, tests, your minutes, what is broken or paused
fsh improve next          # the first step that an agent can do now, and what waits for you
fsh improve judge         # a locked session judges the cards that were drawn; `fsh agent run` does it by itself
fsh improve resume <source> --run R                  # read a source again that was paused
fsh improve take-back fsh-cards:<version> [--undo]   # you alone, in a terminal
fsh review decide --type sample --answers '…'        # you alone; the page Review of `fsh dashboard` writes this line
```

`status` and `next` give numbers and commands to whoever asks, never a card.

## The sample

- **When.** After 100 new cards of the version in use, or 7 days after the last sample (or after the version came into use) when there is at least one new card. fsh draws when `fsh agent run` or `fsh improve judge` works, and at the end of a session that has made cards. No other command draws, and asking again changes nothing: the sample is stored before anybody sees a card of it.
- **What.** 20 cards, or all when there are fewer new ones. Each new card of the version since its last sample has the same chance, also one that was merged, retired or suspended since: whoever has made a card cannot keep it out. The chance comes from the random numbers of the system, and no option sets it.
- **For whom.** A session judges all 20. Up to 10 of them, also drawn by chance, are for you: at most 10 in a week, which runs from Monday to Sunday and begins at 0:00 UTC.
- **People.** Each week up to 5 people whom an agent has called new, and settled alone before that week, come before you once more under People.

**Whoever judges, judges blind.** The page Review and the session show the card as it was made, its quote, the text and who speaks. They show neither which version, model or run has made it, nor when it was drawn, nor what the other judge has said. `fsh improve status` leaves out what a session has said of a card as long as that card waits for you.

## Your answer

On the page [Review](dashboard.md#answering-in-review), under "Cards to check": right, wrong with one of four reasons, or "cannot be told". The answers wait in the browser, and one command stores up to 20 of them:

```bash
fsh review decide --type sample --answers '4711.31af580e307d=right/40 4712.d8d19246a395=wrong:quote/12'
```

It reads the answers back to you in words, then you type `cards`. An answer counts only for the card as you saw it: `31af580e307d` is the mark of that card, and when the card was changed since, nothing is stored for it. The number behind `/` is the seconds that you took, at most 300.

- "Cannot be told" counts as not right: a card that nobody can check by its quote is no good card.
- You may answer once more. The new answer takes the place of the old one and counts as judged now.
- **An answer of a session counts only while it agrees with you:** on at least 90 of 100 of the last 50 cards that both have judged, and at least 10 of them. Yours always count. Where both have judged a card, yours counts.

## A version that is wrong too often stops

After each answer fsh looks at the last 100 judged cards of that version, from 20 on. It stops the version when even the upper end of the 95 % interval (Wilson) is below 90 %: with 20 cards that is 15 right, not 16. This happens in the same step that stores the answer, whoever has given it. A session in the middle of a text stores no further card, and no new one begins until you activate a version.

- **Going on:** `fsh skill activate fsh-cards <version>`, by you. For a version that was stopped, only the cards count that are judged after that.
- **`fsh-people`** is watched in the same way, by your answers alone. When it stops, sessions go on with that version, and everything that they say is a proposal: nobody is settled as new without you.
- Nothing of what was made is changed by a stop. That is the take-back.

## Taking back

`fsh improve take-back fsh-cards:<version>` withdraws every quote that came by this version, and suspends exactly those cards that have no other live quote. A card with a quote from another version stays, with less [support](support.md). Before you type the name it says how many quotes and cards that are, and when the version is the one in use, that no cards are made until you activate one. When the store changes while you read, nothing is taken, and you type the command again.

- **The version is stopped in the same step,** also a retired one, so a session that is still open adds nothing.
- **`--undo`** brings back what the last take-back has taken, and only that: a quote that somebody has decided about since stays as they left it. The version stays stopped until you activate it. A card that comes back has no vector; `fsh embed sync` makes it.
- **`fsh-read/<site>:<number>`** takes back what was read by one version of the marks of a site (`fsh site steps <site>`). When the site is read by them now, they count as broken, and the site is learned again before it is read.
- What a person wrote by hand (`by-hand`) and a draft cannot be taken back.
- The answer also names what an agent should look at again: cards that stay, but were changed by a card of that version, each with the command that undoes it.

## A source that brings nothing

After 20 texts in a row without a new card a source is paused, on a site its author. `fsh agent run`, `fsh queue next`, `fsh agent read --item` and `fsh read --item` pass it over; its items stay in the queue. Counted is the order in which sessions have worked through the texts. A copy of another text does not count, nor does a text on which the session failed; a text with one new card starts the count again.

Whoever asks for one text by its address still gets it, and the source stays paused. `fsh improve resume <source>` ends the pause: the name stands in `fsh improve status`, and the count begins anew. You may type it, or an agent outside a session with `--run`; the row says who did. The loop and a session never do.

## A site that looks different

When the [marks of a site](sessions.md#when-a-site-looks-different) are broken, or their check of 30 days is due, `fsh agent run` learns them again before it takes the next item of that site, at most once a day for each site. The day counts from the beginning of the try, so one that broke off counts as well, and one that you started by hand too. After a try that failed the items wait. Sites that are off, stopped or without a login stay as they are.

## What `forget` does to the count

[`fsh forget`](forget.md) takes the card out of its sample, with every answer about it. The last 100 judged cards then reach further back, or are fewer, and the numbers under Improvement change. `forget` alone neither stops a version nor lets a stopped one go on: fsh looks again with the next answer.

## What it sends

A session that judges sends, for each card, what it says, its quote, up to 600 characters of the text on each side of it, and who is said to speak, to the provider of the program that you have [chosen](sessions.md#an-agent-reads-for-you). The page sends nothing out.
