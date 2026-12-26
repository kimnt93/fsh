# Who says what: graph and timeline

Two commands show what the cards, people, terms and texts of the store have to do with each other. Both only read, and neither has a table of its own: every line comes from the quotes, links and [contradictions](support.md#contradictions) that are stored.

```bash
fsh graph card:40                              # its people, texts, terms and linked cards
fsh graph person:ada-example --depth 2         # also what stands behind these
fsh graph term:ema_10 --from 2026-01-01 --to 2026-03-31
fsh graph content:youtube:abc123def45 --limit 50
fsh timeline card:40                           # month by month
```

A node is `card:<number>`, `person:<id>`, `term:<key>` or `content:<id>`. A person, a card or a term that was merged leads to the one it is now, also after several merges.

## `fsh graph`

```json
{"nodes": [{"id": "card:40", "type": "card", "label": "…", "value": 75}],
 "edges": [{"a": "person:ada-example", "b": "card:40", "kind": "said", "n": 3, "since": "2025-06-15"}],
 "cut": false, "total": 12}
```

The first node is the one you asked for. `value` is the [support](support.md) of a card today; nothing else has one. `n` says how strong an edge is, `since` its first day.

| `kind` | From `a` to `b` | `n` |
|---|---|---|
| `said` | a person who says the claim, to the card | their quotes |
| `from` | a card to a text it is quoted from | quotes from it, for or against |
| `about` | a card to a term | quotes of the card |
| `owns` | a person to a source (a site, a channel) | texts of it |
| `agrees` | two people | cards that both say |
| `disagrees` | two people, each on one side of an open contradiction | such contradictions |
| `related`, `contradicts`, `refines`, `prerequisite`, `example_of` | two linked cards | 1 |

- **What counts.** Active cards and live quotes. A speaker of whom it is not settled that they speak there gets no `said`, and a source no `owns` until its owner is settled. Who only *rejects* a claim has no `said`; `fsh card get <id> --why` shows them.
- **Depth.** `--depth 1` gives the edges of the node, `--depth 2` also those of its neighbours. Between two nodes that are both two steps away no edge is drawn.
- **Too many.** At most `--limit` nodes come back, 500 at the most. The neighbours stay before what stands behind them, the strongest edge first, then the lower id, the same on every call. `cut` is then true and `total` counts all of them. An edge never points to a node that is not there.
- **A period.** `--from` and `--to` keep what was *said* on these days (UTC): the other quotes, and cards of which nobody spoke then, are left out, and `owns` counts the texts published then. `value` stays that of today.

## `fsh timeline`

For each month, from the first quote until now:

| | |
|---|---|
| `for`, `against` | quotes that began to count in this month: they were stored, brought back, moved to this side, or it was settled who speaks |
| `support` | for a card: its support at the end of the month, the number of `fsh card get <id> --as-of <last day>` |
| `cards`, `changed` | for a person, a term or a text: how many of its cards have another number than a month before, and the ten that changed the most, each with `support` and `before` |

For a card, `against` also counts the quotes of people who support a card that contradicts it openly, as its support does. The months are those in which the store learned something, not those in which it was said: that is why a past month keeps its answer.

## Speed

The target is 100 ms (median) for two steps from any card, person or term at full size: 200,000 cards, 1,000,000 text segments. **It is not reached reliably yet.** On a computer that other work shares, usual nodes took 35 to 216 ms, and the busiest ones up to about 2 s: a term on one card in twenty, a person who has said one card in a hundred. Everything around a node is counted for `total`, and that takes the time. [Issue 27](https://github.com/kimnt93/fsh/issues/27) is to reach the target.

`bench/scale.py --size L --check graph` measures it ([Search](search.md#speed)) and exits with 1 when a node misses it. The rows for a person and a term ask for those that come next after the busiest one; the busiest one has a row without a target.
