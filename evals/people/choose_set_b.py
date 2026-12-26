"""Chooses set B of evals/people: 500 places of authors in papers on economics and finance whose ORCID iD came from the publisher.

    uv run --locked python evals/people/choose_set_b.py choose     # asks for lists of works, writes set_b_ids.json
    uv run --locked python evals/people/choose_set_b.py check      # asks for the works of set_b_ids.json, writes nothing

Only a person at a keyboard runs it; no test, no CI run and no command of fsh does. It asks api.openalex.org and nobody else, through the client
of fsh (at least 1 s between two requests, no key, no mail address), for works by field and year or by their ids, at most 300 times in a run.
What comes back stays in memory. Written are ids of works and places, printed are counts: no name, no ORCID iD, no record, also not in an error."""

from __future__ import annotations

import argparse
import json
import random
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, NamedTuple

from fsh.core import http
from fsh.core.output import CliError, Result, run_command

FILE = Path(__file__).with_name("set_b_ids.json")
WORKS = "https://api.openalex.org/works"
FIELD = 20  # OpenAlex: Economics, Econometrics and Finance
YEARS = range(2018, 2026)
MOST_CITED, DRAWN = 10, 8  # pages of 100 works for each year: from the top of the most cited, and from a drawn sample
MOST_REQUESTS = 300  # in one run, the robots.txt of the host included
SEED = 21
SIZE, NAMESAKES, REPEATED = 500, 80, 130  # entries; at most so many of them share a name; so many authors stand in two or three of them


class Entry(NamedTuple):
    """One author of one work. Only `work` and `place` ever leave this process."""

    work: str
    place: int  # the index in the list `authorships` of the work, from 0
    orcid: str
    name: str


class Client:
    def __init__(self) -> None:
        self.asked = 1  # the robots.txt, which the client of fsh asks for once a day

    def works(self, **params: Any) -> list[dict[str, Any]]:
        if self.asked >= MOST_REQUESTS:
            raise CliError("BUDGET_EXHAUSTED", f"{MOST_REQUESTS} requests are the most for one run")
        self.asked += 1
        return http.get_json("openalex", WORKS, params={"select": "id,authorships", "per-page": 100, **params}, retries=0)["results"]


def plain(name: str) -> str:
    """A name without accents, case, signs and word order. Two authors share a name when this is equal."""
    letters = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return " ".join(sorted(re.sub(r"[\W_]+", " ", letters.casefold()).split()))


def entries(works: Iterable[dict[str, Any]]) -> list[Entry]:
    """The authors with an ORCID iD from the publisher and a name of two words or more. A work in which one iD stands at two authors is left
    out: one of the two is wrong."""
    found: dict[tuple[str, int], Entry] = {}
    for work in works:
        authors = work.get("authorships") or []
        ids = [m.group(0) if (m := re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", a.get("raw_orcid") or "")) else "" for a in authors]
        if max(Counter(filter(None, ids)).values(), default=0) > 1:
            continue
        key = work["id"].rpartition("/")[2]
        for place, (author, orcid) in enumerate(zip(authors, ids)):
            name = plain(author.get("raw_author_name") or "")
            if orcid and " " in name and (author.get("author") or {}).get("id"):
                found[key, place] = Entry(key, place, orcid, name)
    return list(found.values())


def groups(pool: Iterable[Entry], field: str) -> dict[str, list[Entry]]:
    out: dict[str, list[Entry]] = defaultdict(list)
    for e in pool:
        out[getattr(e, field)].append(e)
    return out


def counts(chosen: list[Entry]) -> dict[str, int]:
    """What the issue asks of set B."""
    return {"entries": len(chosen), "works": len({e.work for e in chosen}), "authors": len({e.orcid for e in chosen}),
            "authors_in_two_or_more": sum(len(g) > 1 for g in groups(chosen, "orcid").values()),
            "entries_that_share_their_name": sum(len(g) for g in groups(chosen, "name").values() if len({e.orcid for e in g}) > 1)}


def choose(pool: list[Entry], rng: random.Random) -> list[Entry]:
    pool = rng.sample(sorted(pool), len(pool))
    chosen: dict[Entry, None] = {}
    # 1. one entry for each of two or more authors with one name
    for same in groups(pool, "name").values():
        firsts = [g[0] for g in groups(same, "orcid").values()]
        if len(firsts) > 1 and len(chosen) + len(firsts) <= NAMESAKES:
            chosen.update(dict.fromkeys(firsts))
    # 2. two or three entries of one author, in different works
    several = [g for g in groups(pool, "orcid").values() if len(g) > 1]
    for g in several[:REPEATED]:
        chosen.update(dict.fromkeys(g[:rng.choice((2, 2, 3))]))
    # 3. any others
    for e in pool:
        if len(chosen) >= SIZE:
            break
        chosen[e] = None
    return sorted(chosen, key=lambda e: (int(e.work[1:]), e.place))


def cmd_choose() -> Result:
    client, works = Client(), []
    for year in YEARS:
        which = f"primary_topic.field.id:{FIELD},publication_year:{year}"
        for page in range(1, MOST_CITED + 1):
            works += client.works(filter=which, sort="cited_by_count:desc", page=page)
        for page in range(1, DRAWN + 1):
            works += client.works(filter=which, sample=100 * DRAWN, seed=SEED, page=page)
    pool = entries(works)
    chosen = choose(pool, random.Random(SEED))
    n = counts(chosen)
    if n["entries"] != SIZE or n["authors_in_two_or_more"] < 100 or n["entries_that_share_their_name"] < 50:
        raise CliError("VALIDATION_ERROR", f"nothing written: {n} of {counts(pool)}", "ask for more pages")
    lines = ",\n".join(json.dumps({"work": e.work, "place": e.place}) for e in chosen)
    FILE.write_text(f'{{"entries": [\n{lines}\n]}}\n', encoding="utf-8")
    return Result({"requests": client.asked, "pool": counts(pool), "chosen": n})


def cmd_check() -> Result:
    stored = {(e["work"], e["place"]) for e in json.loads(FILE.read_text(encoding="utf-8"))["entries"]}
    ids, client, works = sorted({work for work, _ in stored}), Client(), []
    for i in range(0, len(ids), 100):
        works += client.works(filter="openalex:" + "|".join(ids[i:i + 100]))
    there = [e for e in entries(works) if (e.work, e.place) in stored]
    return Result({"requests": client.asked, "stored": len(stored), "found_again": counts(there)})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["choose", "check"])
    what = parser.parse_args().what
    run_command(f"set_b.{what}", cmd_choose if what == "choose" else cmd_check)


if __name__ == "__main__":
    main()
