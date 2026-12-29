# One row of a rulebook

The file is a list with one row for each category.

```json
[{"person_id": "example-swing-trader", "skill_name": "example-swing-trader-core", "category": "trade_management",
  "title": "Trade management: partials and moving-average trails",
  "summary": "Sells 1/4-1/3 into strength after 3-5 days and trails the rest with the 10-day (20-day for slower names).",
  "content_markdown": "## Rules\n1. After 3-5 days in a breakout position, sell 1/4-1/3. (cards 41)\n2. Exit the rest on the first daily close below the 10-day MA; use the 20-day on slower stocks. (cards 41, 58)\n",
  "rules": [{"rule": "After 3-5 days, sell 1/4-1/3 of a breakout position.", "card_ids": [41]},
            {"rule": "Exit the remainder on the first daily close below the 10-day MA (20-day for slower stocks).", "card_ids": [41, 58]}]}]
```

- `skill_name` is `<person>-core`. Only somebody who teaches methods under names of their own gets one for each, such as `example-vcp`.
- `rules` has one entry for each numbered rule, with at least one card.
- Sending the same category again replaces the row.
