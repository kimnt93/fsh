# Playbooks: what "explore X" means, step by step

Read `docs/agent-guide.md` first (rules, definition of done). Each playbook ends with `kb audit` numbers in your report. `S="uv run fsh kb"`; every write has `--run R`.

## 1. A list of people ("Nobel laureates", "100 central bankers", "channels that teach trading")

1. Get the list from a page you opened: `web.py fetch <list url>` (Wikipedia list, official site). Keep the rows as a plan file in the temp dir, not in the repo.
2. For each person, **one at a time** (newest to oldest when asked): `person candidates` (score 1.0 is proof; an equal name alone is not the same person) → gate (`relevance` + one fact from a page you read) → `person upsert` → `person-explorer` steps 2–9. Do not create 100 stubs first and "fill later".
3. Content for scholars and officials: their own text. Order of preference: lecture/speech pages (nobelprize.org lectures, central bank speech archives, BIS), their working papers (`research.py search "<name>"`, `research.py fetch`), their lecture notes on their university site (`web.py fetch`, `document.py fetch` for PDFs), books (playbook 3).
4. Progress is `kb audit` (people with an active card / total), not the plan file.

## 2. A channel, newsletter, podcast, feed

`profile <target> --ingest` → create/attach the person (person-explorer) → `list <target> --catalog [--tab all]` → rank the inventory → `fetch --ingest` the top 10 (popular + teaching) → mine → queue the rest. Blocked transcripts: record the reason, queue, move on.

## 3. Books

1. fsh downloads no books. The user gives you a file, or the author or publisher offers an open one on their own page.
2. `document.py fetch <path> --ingest --run R` (real text, chunked). Without a file: note the title and queue nothing.
3. Mine in order, 8000-char chunks, all chunks or skip with a reason (`content done --upto-seq`). A book without full text yields **no cards**.
4. Link the book to its author (`person`), and to the people it names as mentors (queue, `origin=citation`).

## 4. Papers

`papers.py search|trending` (arXiv), `research.py search --filter` (OpenAlex/Semantic Scholar), then `fetch <id> [--pdf]` to get the **full text**; abstract-only is allowed only for triage and marks cards `evidence_level: claimed` with a note. Link authors to persons with `research.py profile` (OpenAlex id in `external_ids`). Papers with code: `github.py` for the repository, read its README and results, do not run foreign code.

## 5. Executives, central bankers, regulators

Primary sources: speeches, testimony, letters, interviews, annual letters (`web.py fetch` on the institution's own site). Profile fields from the institution's official bio page. Cards only from the text of what they said.

## 6. One episode or article from someone you do not know

`podcast.py fetch <url> --ingest` or `web.py fetch <url> --ingest` → read the description and the page about the show → who speaks? (`person-matcher`, guests named in the title/description) → if in scope, `person-explorer` on the person's own site; if the speaker is a guest, search for their own site and homepage.

## 7. "Find 20–30 new people on X"

Search with your own web search and `podcast.py search`, collect candidates, drop whom `person candidates` proves to be there (score 1.0), apply the gate, and run the per-person loop on each. Report the names that passed, the ones skipped and why.

## 8. Reporting

End every task with: audit before/after, counts (listed / fetched / mined / cards), blocked (platform, code, hint), queued, doubts. Never report a number you did not read from a command.
