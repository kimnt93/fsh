# Records of the gate

One file for each changed version of `fsh-cards` or `fsh-people` that has done all the hidden cases: `<skill>-<version>.json`. `fsh skill gate` writes it, passed or not, and the pull request that changes the skill holds it. How the gate works: [`docs/skills.md`](../../docs/skills.md#the-gate-when-a-changed-version-counts); its rules: [`specs/06-explore-improve-eval.md`](../../specs/06-explore-improve-eval.md) §2.4.

```json
{"skill": "fsh-cards", "old": "0f1e2d3c4b5a", "new": "a5b4c3d2e1f0", "set": "<checksum of the hidden cases>", "uses": [3], "cases": 188, "wins": 2, "losses": 3,
 "solved": {"first": 184, "old": 184, "new": 183}, "mistake": {"runs": 9, "old": 1, "new": 8}, "open": {"old": 95.7, "new": 94.3, "runs": 1},
 "program": "claude", "model": "<model>", "at": "2026-12-30", "passed": true}
```

| Field | Says |
|---|---|
| `old`, `new` | the version that was in use, and the changed one |
| `set`, `uses` | which hidden cases, and the numbers of their uses that are added up |
| `cases`, `wins`, `losses` | over all these uses: how many cases, how many only `new` solved, how many only `old` solved |
| `solved` | cases solved by each version; `first` is what the active version of that day solved in the first use of the set with this program and model |
| `mistake` | how often each version repaired the mistake that the owner had marked, of 9 runs |
| `open` | points on the open cases, and how often they were done (1 or 3 times) |

It names no case and no mistake, only totals. Nobody writes one by hand: a store lets a version count only when every rule holds for the numbers of its record, worked out again. A record with invented numbers that fit together would still count, so whoever merges a pull request with a record asks the owner whether they ran it.
