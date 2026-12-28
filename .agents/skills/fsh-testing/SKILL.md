---
name: fsh-testing
description: How fsh is tested — which folder a test belongs to, what a test may never touch (the home folder of the user, a real site, a real login, a real model), the logic gate with its rules and planted faults, the browser tests, recorded answers, golden sets, speed, and what CI runs. Open it before you write or change a test of fsh, run its checks, or look into a red one. For developing fsh, not for using it.
license: MIT
metadata:
  author: finsocnet
  version: "1.0.0"
---

# Testing fsh

## What to run

| You want | Run |
|---|---|
| the tests of what you changed | `uv run pytest -q <files>` |
| everything, as CI runs it on every pull request: the lock file, the offline suite, the start time | `make verify` |
| the tests of the browser, on an invented site at 127.0.0.1 | `uv run pytest tests/browser` (the Firefox of fsh: `uv run fsh browser install`; `BROWSER_TESTS=must` turns a skipped test into a failure) |
| the page of the dashboard | `npm --prefix web test`, `make -C web verify`, `make -C web live` ([`web/README.md`](../../../web/README.md)) |
| the rules of the risky logic | the gate on `logic.json` (below) |
| the start time of commands | `python bench/cli_speed.py --check help,cold` |
| search, people and the graph at full size | `python bench/scale.py --size L --check` |
| what an agent writes with the instructions of today | `uv run fsh eval …` ([`evals/README.md`](../../../evals/README.md)) |
| real platforms, by hand | `uv run pytest -m live -k <platform>` |

## Where a test belongs

| Folder | Holds |
|---|---|
| `tests/unit/` | functions and rules without a database or a process of its own; what every text and folder of the repository must keep |
| `tests/integration/` | commands against a database that all migrations have made, the wheel that is built and installed, several processes at once |
| `tests/browser/` | the real Firefox on the invented site of `tests/fakesite/` |
| `tests/agent/` | locked sessions, with invented agent programs |
| `tests/dashboard/` | the server of `fsh dashboard` and its page |
| `tests/fixtures/` | recorded answers of the platforms |

- Every reader has tests on recorded answers, every `kb` command one against a temporary database. A test that needs a real platform is marked `@pytest.mark.live`; the default run leaves it out.
- `tests/conftest.py` gives every run an invented home folder and lets no test leave this computer. A command in a process of its own gets `clean_env()`.
- `tests/integration/kb_answers/` holds recorded answers. A change of an answer on purpose changes the record in the same commit.

## What a test never does

- It never reads or writes the home folder of the user, a login, a cookie file or a database of theirs.
- It sends no request to a real site, and starts no session with a real model.
- It imitates the terminal of the user only inside an invented home.
- No rule, planted fault or test is left out, skipped or made weaker to get a pass.
- Names, people, texts and addresses in it are invented.

## Risky logic: the rules in `logic.json`

Logic where a wrong result links words to the wrong person, sends what must not leave, shows what is locked or loses what is stored has a rule there: an id, one sentence, its source, an allowed and a refused case, and the tests that hold it. Some have a proof in Lean or a TLA+ model in `logic/`, too.

- The rules come word for word from the accepted plan or the issue.
- A rule has planted faults (`faults`): changes of the code that its tests must notice. When you change a line that a fault names, change the fault with it.
- Property tests take their number of cases from `LOGIC_CASES` (`logic/every.py`): some in `make verify`, many in the gate.
- The repair of a rule brings a planted fault that takes it out again.

## What CI runs

`.github/workflows/ci.yml` runs `make verify` on every pull request, with the browser tests. `.github/workflows/web.yml` makes every picture of the page and opens it on the real commands, when `web/`, `fsh/`, `migrations/` or `tests/dashboard/` changes. The logic gate does not run there.
