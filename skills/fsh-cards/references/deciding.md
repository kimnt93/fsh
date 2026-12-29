# Same, refines, related, contradicts, disputes or new

For each new card fsh shows up to ten stored ones that are like it. A locked session decides with these rules, and a person who writes a card by hand does the same. You use them when you merge, link or review. [Thirteen worked decisions](decision_examples.md).

| Label | Meaning |
|---|---|
| `same` | the same claim, conditions that go together, the same action and horizon (or one of them is `n/a`), instruments that overlap; the wording may differ |
| `refines` | the same claim; the new card adds a condition, a number, a variant or an exception |
| `related` | the same subject or family of setups, another claim, such as the entry and the stop of one setup |
| `contradicts` | the same conditions, the opposite action or outcome |
| `disputes` | the speaker says that this claim is wrong, and states no rule of their own |
| `new` | nothing in the store is one of these |

## The decision for a card

- It only rejects the claim of a stored card: `disputes`, with that card as `target_card_id`. The quote counts against the card, and no new card is made. When no stored card holds the claim, never store it as `new`: the speaker would stand there as its supporter. Write what they do say (`… THEN AVOID …`).
- Any `same`: `same`, with the best of them as `target_card_id`.
- Else any `refines`: `refines`, with `target_card_id` and `updates`.
- Else `new`, or `related` or `contradicts` with an entry in `links` for **every** card of that kind.

## Rules

1. The same topic is never enough for `same`. Look at the conditions, the action, the horizon and the instruments.
2. The opposite action under the same conditions is `contradicts`, never `same`.
3. Different people who say the same: `same`. One card with many citations is what makes the support.
4. A special case of a broader card with another action: `related`, relation `example_of`.
5. Not sure between `same` and `related`: `related`.
6. No candidates: `new`, with `"candidate_ids": []` and the rationale `"no candidates"`.
7. Another number for the same rule (10% and 8%): `refines` with `notes_append`. The stored number is never overwritten.
8. A speaker with a rule of their own ("do not hold, sell before"): `contradicts`, not `disputes`. The two cards get an open contradiction, which lowers the support of both.
9. `evidence_level` of the new card is that of *this quote*: what the speaker shows here, not what others showed for the same claim. A `same` or `refines` with stronger evidence raises the card by itself: fsh keeps the strongest live quote for it.

## The file for `fsh card commit`

```json
[{
  "index": 0,
  "new_card": {"...": "the validated card with its citation"},
  "candidate_ids": [41, 77],
  "decision": "refines",
  "target_card_id": 41,
  "updates": {
    "conditions_add": ["slower stocks use ma_20"],
    "numbers_set": {"trail_ma_slow": 20},
    "aliases_add": ["the 20"],
    "terms_add": ["ma_20"],
    "notes_append": "Variant: ma_20 for slower stocks."
  },
  "links": [{"to_card": 77, "relation": "related", "rationale": "Same setup family; 77 is the stop rule."}],
  "rationale": "Same partial-then-trail rule as 41; adds the ma_20 variant."
}]
```

`updates` (only with `refines`): `conditions_add`, `numbers_set` (new keys only), `aliases_add`, `terms_add`, `entities_add`, `notes_append`, `evidence_level_upgrade` (upward only; not needed for the evidence of the new quote), `invalidation_set` (only when it is empty). `claim`, `subject`, `kind` and `action` never change this way.

Relations of a link: `related`, `contradicts`, `prerequisite`, `example_of`, `refines`.

The answer for each card is `committed`, `already_committed` (it was sent before, nothing happens twice) or `error`. `CONFLICT`: the target was merged or retired meanwhile. Ask for the candidates of that card again and decide anew.
