"""`fsh eval prepare|score|run` (specs/06-explore-improve-eval.md §3). Scripts never call an LLM (ADR-002):
the harness agent produces the outputs, these functions only prepare inputs and score outputs deterministically."""

from __future__ import annotations

import argparse
import logging
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable, Iterator, NamedTuple

from fsh.core import cards as cards_mod, config, content as content_mod, evidence, migrations, output
from fsh.core.db import connect
from fsh.core.normalize import quote_in
from fsh.core.output import CliError, Result

SETS = ("transform", "dedup", "search", "attribution")
LINE_RE = re.compile(r"^\[#(\d+) \| ([^\]]*)\] ?(.*)$")
CONTENT_TYPE = {"youtube": "video", "podcast": "episode", "reddit": "thread", "book": "book", "stackexchange": "question",
                "tradingview": "script", "forum": "post", "x": "post", "medium": "article", "discord": "chat_window"}
TERMS_MATCH = 0.6


def evals_dir() -> Path:
    return config.repo_root() / "evals"


def case_files(set_name: str) -> list[tuple[str, Path]]:
    base = evals_dir() / set_name
    if not base.exists():
        return []
    if set_name == "transform":
        return [(d.name, d) for d in sorted(base.iterdir()) if d.is_dir()]
    return [(f.stem, f) for f in sorted(base.glob("*.json"))]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# --- prepare --------------------------------------------------------------------------------------------

def prepare(set_name: str, out: Path) -> dict[str, Any]:
    if set_name not in SETS:
        raise CliError("USAGE", f"set must be one of {', '.join(SETS)}")
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, path in case_files(set_name):
        if set_name == "transform":
            data = read(path / "input.json")
            fn = f"{name}.input.json"
        elif set_name == "dedup":
            d = read(path)
            data = {"new_card": d["new_card"], "candidates": d["candidates"]}
            fn = f"{name}.input.json"
        elif set_name == "search":
            d = read(path)
            data = {"question": d["question"]}
            fn = f"{name}.input.json"
        else:
            d = read(path)
            data = {"chunk_view": d["chunk_view"], "cast": d["cast"]}
            fn = f"{name}.input.json"
        (out / fn).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        written.append(fn)
    produce = {"transform": "<case>.cards.json (array of cards, [] when there is no knowledge)",
               "dedup": "<case>.decision.json ({decision, target_card_id})",
               "search": "<case>.query_card.json",
               "attribution": "<case>.attribution.json ({seq: person_id})"}[set_name]
    return {"set": set_name, "cases": len(written), "dir": str(out), "agent_must_write": produce,
            "then": f"fsh eval score {set_name} --outputs <dir>"}


# --- helpers --------------------------------------------------------------------------------------------

def parse_chunk_view(view: str) -> list[dict[str, Any]]:
    segs: list[dict[str, Any]] = []
    for line in view.splitlines():
        m = LINE_RE.match(line)
        if m:
            seq, desc, text = int(m.group(1)), m.group(2), m.group(3)
            kind = "code" if "code " in desc else "page" if "page " in desc else "post" if desc.startswith("comment") else "transcript"
            segs.append({"seq": seq, "kind": kind, "text": text})
        elif segs and not line.startswith(("CONTENT", "SOURCE", "PEOPLE", "SEGMENTS")):
            segs[-1]["text"] += "\n" + line
    return segs


def scratch_db(root: Path) -> sqlite3.Connection:
    logging.getLogger("fsh.migrations").setLevel(logging.WARNING)
    conn = connect(root / "eval.db")
    migrations.migrate(conn)
    from fsh.core.kb_cli import load_seed
    load_seed(conn)
    return conn


def _accepts(expected: Any, actual: Any) -> bool:
    if isinstance(expected, list):
        return actual in expected or (actual is None and "NONE" in expected) or (actual == "NONE" and None in expected)
    return actual == expected


def card_matches(expected: dict[str, Any], produced: dict[str, Any]) -> bool:
    if not _accepts(expected["kind"], produced.get("kind")):
        return False
    if not _accepts(expected["category"], produced.get("category")):
        return False
    if "action" in expected and not _accepts(expected["action"], produced.get("action")):
        return False
    exp_terms = set(expected.get("terms", []))
    if exp_terms and len(exp_terms & set(produced.get("terms", []))) / len(exp_terms) < TERMS_MATCH:
        return False
    if expected.get("segment_seq") is not None and produced.get("citation", {}).get("segment_seq") != expected["segment_seq"]:
        return False
    return True


# --- scoring --------------------------------------------------------------------------------------------

def score_transform(outputs: Path) -> dict[str, Any]:
    failures: list[dict[str, str]] = []
    exp_total = prod_total = matched = valid = 0
    nocard_cases = nocard_ok = 0
    with tempfile.TemporaryDirectory() as tmp:
        conn = scratch_db(Path(tmp))
        run = conn.execute("INSERT INTO agent_runs (skill) VALUES ('eval')").lastrowid
        for name, path in case_files("transform"):
            inp, exp = read(path / "input.json"), read(path / "expected.json")["cards"]
            out_file = outputs / f"{name}.cards.json"
            if not out_file.exists():
                failures.append({"case": name, "reason": "no output file"})
                exp_total += len(exp)
                nocard_cases += not exp
                continue
            produced = read(out_file)
            if not isinstance(produced, list):
                failures.append({"case": name, "reason": "output is not an array"})
                continue
            conn.execute("DELETE FROM card_citations")
            cid = inp.get("content_id") or f"youtube:{name}"
            segs = parse_chunk_view(inp["chunk_view"])
            for p in inp.get("cast", []):
                if p.get("person_id"):
                    conn.execute("INSERT OR IGNORE INTO persons (id, canonical_name) VALUES (?, ?)", (p["person_id"], p.get("name", p["person_id"])))
            plat = cid.split(":")[0]
            if not conn.execute("SELECT 1 FROM contents WHERE id = ?", (cid,)).fetchone():
                content_mod.add_content(conn, {"id": cid, "platform": plat, "content_type": CONTENT_TYPE.get(plat, "post"), "fetch_method": "eval-fixture",
                                               "segments": [{"seq": s["seq"], "kind": s["kind"], "locator": {}, "text": s["text"]} for s in segs]}, run)
            exp_total += len(exp)
            prod_total += len(produced)
            if not exp:
                nocard_cases += 1
                if not produced:
                    nocard_ok += 1
                else:
                    failures.append({"case": name, "reason": f"expected no cards, produced {len(produced)}"})
            free = list(exp)
            for i, card in enumerate(produced):
                probs, _ = cards_mod.validate_card(conn, card)
                if not probs:
                    valid += 1
                else:
                    failures.append({"case": name, "reason": f"card {i} invalid: {probs[0]['code']} {probs[0]['problem']}"})
                hit = next((e for e in free if card_matches(e, card)), None)
                if hit:
                    free.remove(hit)
                    matched += 1
            for e in free:
                if exp:
                    failures.append({"case": name, "reason": f"expected {e['kind']} card on segment {e.get('segment_seq')} not produced"})
        conn.close()
    return {"set": "transform", "n": len(case_files("transform")), "metrics": {
        "validity": round(valid / prod_total, 3) if prod_total else None,
        "recall": round(matched / exp_total, 3) if exp_total else None,
        "precision": round(matched / prod_total, 3) if prod_total else None,
        "no_card_accuracy": round(nocard_ok / nocard_cases, 3) if nocard_cases else None}, "failures": failures}


MERGING = {"same", "refines"}
NON_MERGING = {"new", "related", "contradicts"}


def score_dedup(outputs: Path) -> dict[str, Any]:
    failures, correct, n, wrong_merge, non_merge_cases = [], 0, 0, 0, 0
    for name, path in case_files("dedup"):
        case = read(path)
        n += 1
        out_file = outputs / f"{name}.decision.json"
        expected, target = case["expected_decision"], case.get("expected_target")
        non_merge_cases += expected in NON_MERGING
        if not out_file.exists():
            failures.append({"case": name, "reason": "no output file"})
            continue
        got = read(out_file)
        dec, tgt = got.get("decision"), got.get("target_card_id")
        if expected in NON_MERGING and dec in MERGING:
            wrong_merge += 1
        if dec == expected and (target is None or tgt == target):
            correct += 1
        else:
            failures.append({"case": name, "reason": f"expected {expected}" + (f" -> {target}" if target else "") + f", got {dec}" + (f" -> {tgt}" if tgt else "")})
    return {"set": "dedup", "n": n, "metrics": {"accuracy": round(correct / n, 3) if n else None,
            "wrong_merge_rate": round(wrong_merge / non_merge_cases, 3) if non_merge_cases else None}, "failures": failures}


def score_attribution(outputs: Path) -> dict[str, Any]:
    failures, total, ok = [], 0, 0
    cases = case_files("attribution")
    for name, path in cases:
        exp = read(path)["expected"]
        out_file = outputs / f"{name}.attribution.json"
        got = read(out_file) if out_file.exists() else {}
        if not out_file.exists():
            failures.append({"case": name, "reason": "no output file"})
        for seq, person in exp.items():
            total += 1
            if str(got.get(str(seq))) == str(person):
                ok += 1
            elif out_file.exists():
                failures.append({"case": name, "reason": f"segment {seq}: expected {person}, got {got.get(str(seq))}"})
    return {"set": "attribution", "n": len(cases), "metrics": {"accuracy": round(ok / total, 3) if total else None}, "failures": failures}


def score_search(outputs: Path, mode: str = "lexical") -> dict[str, Any]:
    fixture = evals_dir() / "search" / "fixture_db.sql"
    if not fixture.exists():
        raise CliError("NOT_FOUND", "evals/search/fixture_db.sql does not exist")
    failures, hits, mrr_sum, n = [], 0, 0.0, 0
    exp_total = 0
    with tempfile.TemporaryDirectory() as tmp:
        conn = scratch_db(Path(tmp))
        conn.executescript(fixture.read_text(encoding="utf-8"))
        if mode in ("semantic", "hybrid"):
            from fsh.core import embed
            embed.sync(conn, ["card"])
        keys = {r["id"]: (re.search(r"fixture_key:\s*(\S+)", r["notes"] or "") or [None, None])[1] for r in conn.execute("SELECT id, notes FROM knowledge_cards")}
        for name, path in case_files("search"):
            case = read(path)
            n += 1
            out_file = outputs / f"{name}.query_card.json"
            if not out_file.exists():
                failures.append({"case": name, "reason": "no output file"})
                exp_total += len(case["expected_card_refs"])
                continue
            try:
                res = cards_mod.search_cards(conn, read(out_file), None, 10, mode)["results"]
            except CliError as e:
                failures.append({"case": name, "reason": f"invalid query card: {e.message}"})
                exp_total += len(case["expected_card_refs"])
                continue
            ranked = [keys.get(r["card"]["id"]) for r in res]
            expected = set(case["expected_card_refs"])
            exp_total += len(expected)
            found = expected & set(ranked)
            hits += len(found)
            first = next((i for i, k in enumerate(ranked, 1) if k in expected), None)
            mrr_sum += 1 / first if first else 0
            if expected - found:
                failures.append({"case": name, "reason": f"missing {sorted(expected - found)} in top 10"})
            if set(case.get("must_not", [])) & set(ranked):
                failures.append({"case": name, "reason": f"returned forbidden {sorted(set(case['must_not']) & set(ranked))}"})
        conn.close()
    return {"set": "search", "mode": mode, "n": n, "metrics": {"recall@10": round(hits / exp_total, 3) if exp_total else None,
            "mrr": round(mrr_sum / n, 3) if n else None}, "failures": failures}


SCORERS = {"transform": score_transform, "dedup": score_dedup, "attribution": score_attribution, "search": score_search}
TARGETS = {"transform": {"validity": (">=", 1.0), "recall": (">=", 0.80), "precision": (">=", 0.75)},
           "dedup": {"accuracy": (">=", 0.85), "wrong_merge_rate": ("<=", 0.03)},
           "search": {"recall@10": (">=", 0.80)}, "attribution": {"accuracy": (">=", 0.85)}}


def with_targets(report: dict[str, Any]) -> dict[str, Any]:
    t = TARGETS.get(report["set"], {})
    report["targets"] = {k: {"target": f"{op} {v}", "met": (report["metrics"].get(k) is not None and (report["metrics"][k] >= v if op == ">=" else report["metrics"][k] <= v))}
                         for k, (op, v) in t.items()}
    return report


# --- people: who said it (FSH-08) -----------------------------------------------------------------------
# How each number is computed stands in evals/README.md. Of set B, names, iDs and records stay in the home folder of the user: what this part prints
# or raises about it holds counts, and ids that stand in set_b_ids.json.

WORKS = "https://api.openalex.org/works"
PEOPLE_SEED = 8
MOST_MISSING = 25  # entries of set B that may be gone; with more it is another set
REVIEWED = ("same", "new", "no-person", "owner")
NOBODY, SOMEBODY_NEW = "no-person", "new"  # as a truth and as an outcome; anything else is the id of a person
HIDDEN = ("raw_orcid", "observed_orcids", "orcid")


class Case(NamedTuple):
    id: str
    mention: dict[str, Any]
    people: list[evidence.Person]
    truth: str
    beside: frozenset[str] = frozenset()
    topics: tuple[str, ...] = ()


def people_dir() -> Path:
    return config.data_dir() / "evals" / "people"


def _keep(path: Path, data: Any) -> None:
    """Write a file that only the user can read, whole or not at all."""
    for d in (path.parent.parent, path.parent):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        d.chmod(0o700)
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    part.replace(path)


def cases_a() -> list[Case]:
    given = read(evals_dir() / "people" / "set_a.json")
    people = [evidence.person(p) for p in given["people"]]
    return [Case(m["id"], m["mention"], people, m["person"] or (NOBODY if m["group"] == "company_or_channel" else SOMEBODY_NEW)) for m in given["mentions"]]


def _entries_b() -> list[tuple[str, int]]:
    return [(e["work"], e["place"]) for e in read(evals_dir() / "people" / "set_b_ids.json")["entries"]]


def _records_file() -> Path:
    return people_dir().parent / "records" / "openalex_works.json"  # it holds the truth, so not beside the questions


def fetch_works() -> dict[str, int]:
    """Ask OpenAlex for the works of set B that are not here yet, 100 in a request. A work that is gone is kept as gone and is not asked for again."""
    from fsh.core import http
    path = _records_file()
    held = read(path) if path.exists() else {}
    wanted, asked = [w for w in dict.fromkeys(w for w, _ in _entries_b()) if w not in held], 0
    for i in range(0, len(wanted), 100):
        some = wanted[i:i + 100]
        found = http.get_json("openalex", WORKS, params={"select": "id,authorships,topics", "per-page": 100, "filter": "openalex:" + "|".join(some)}, retries=0)["results"]
        asked += 1
        by_id = {w["id"].rpartition("/")[2]: w for w in found}
        held |= {w: by_id.get(w) for w in some}
        _keep(path, held)
    return {"requests": asked, "works": sum(1 for w in held.values() if w), "gone": sum(1 for w in held.values() if not w)}


def without_truth(work: dict[str, Any]) -> dict[str, Any]:
    """The work as the matcher may see it: without `raw_orcid`, `author.orcid` and `author.observed_orcids` of any author."""
    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k not in HIDDEN}
        return [clean(v) for v in value] if isinstance(value, list) else value
    return clean(work)


def _orcid(author: dict[str, Any], *path: str) -> str | None:
    value: Any = author
    for p in path:
        value = (value or {}).get(p)
    m = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", str(value or "").upper())
    return m[0] if m else None


def _author(works: dict[str, Any], work: str, place: int) -> dict[str, Any] | None:
    """The author at this place, when the work and the iD of the publisher are still there."""
    authors = (works.get(work) or {}).get("authorships") or []
    return authors[place] if place < len(authors) and _orcid(authors[place], "raw_orcid") else None


def cases_b(works: dict[str, Any]) -> tuple[list[Case], list[str]]:
    """Entry by entry in the order of the file. Known are the people that the entries before it make up, grouped by the truth, so a mistake of the
    matcher does not spoil the next case. Only this function reads the truth; what goes into a case comes from `without_truth`."""
    from fsh.adapters.research import people_of, topics_of
    entries = _entries_b()
    draw = random.Random(f"people {PEOPLE_SEED}")  # letters, and another draw than the numbers of the questions: nothing ties a person to an entry
    labels = ["person-" + "".join(draw.choices("bcdfghjklmnpqrstvwxz", k=12)) for _ in entries]
    known: dict[str, dict[str, Any]] = {}  # by the truth
    cases, missing = [], []
    for (work, place), label in zip(entries, labels):
        author = _author(works, work, place)
        if author is None:
            missing.append(f"{work}/{place}")
            continue
        seen = without_truth(works[work])
        everybody, topics = people_of(seen), topics_of(seen)
        m = everybody[place]
        me = evidence.beside_key(m.get("name", ""))
        beside = {evidence.beside_key(o["name"]) for i, o in enumerate(everybody) if i != place and o.get("name")} - {me}
        truth = _orcid(author, "raw_orcid") or ""
        p = known.get(truth)
        cases.append(Case(f"{work}/{place}", m, [evidence.person(k) for k in known.values()], p["id"] if p else SOMEBODY_NEW, frozenset(beside), tuple(topics)))
        p = known.setdefault(truth, {"id": label, "names": [], "registry": {"openalex": []}, "employer": [], "topics": [], "beside": []})
        for field, more in (("names", [m.get("name")]), ("employer", [m.get("affiliation")]), ("topics", topics), ("beside", sorted(beside))):
            p[field] = list(dict.fromkeys([*p[field], *filter(None, more)]))
        p["registry"]["openalex"] += [i for i in [m.get("registry", {}).get("openalex")] if i]
    return cases, missing


def author_ids_right(works: dict[str, Any]) -> dict[str, Any]:
    """How often `author.id` is right in set B."""
    found = [(a, _orcid(a, "raw_orcid"), ((a.get("author") or {}).get("id"))) for w, p in _entries_b() if (a := _author(works, w, p))]
    people_of_id: dict[str, set[str]] = {}
    ids_of: dict[str, set[str]] = {}
    for _, orcid, oid in found:
        if oid:
            people_of_id.setdefault(oid, set()).add(orcid or "")
            ids_of.setdefault(orcid or "", set()).add(oid)
    right = sum(bool(oid) and len(people_of_id[oid]) == 1 and _orcid(a, "author", "orcid") in (None, orcid) for a, orcid, oid in found)
    return {"right": right, "of": len(found), "share": _share(right, len(found)), "without_an_id": sum(not oid for _, _, oid in found), "one_id_for_two_people": sum(len(o) > 1 for o in people_of_id.values()),
            "another_orcid_at_the_author": sum(_orcid(a, "author", "orcid") not in (None, orcid) for a, orcid, _ in found), "authors_with_two_ids_or_more": sum(len(i) > 1 for i in ids_of.values())}


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def judged(cases: list[Case]) -> list[evidence.Verdict]:
    return [evidence.judge(c.mention, c.people, beside=c.beside, topics=c.topics) for c in cases]


def _numbers(cases: list[Case]) -> list[int]:
    """Drawn once for every case, so a question says nothing about its place in the set, and keeps its number when another one falls away."""
    return random.Random(PEOPLE_SEED).sample(range(1000, 10000), len(cases))


def people_behind(cases: list[Case], verdicts: list[evidence.Verdict]) -> dict[int, dict[str, str]]:
    """The person behind each label of a question that shows its own labels: c1 is the first candidate. This key is never written down."""
    return {n: {f"c{i}": c.id for i, c in enumerate(v.candidates, 1)} for n, v in zip(_numbers(cases), verdicts) if v.status == "review"}


def questions(cases: list[Case], verdicts: list[evidence.Verdict], own_labels: bool = False) -> dict[str, Any]:
    """What `fsh review list --type person` would show, without anything that tells the case or the truth. With `own_labels` a label holds in one question
    only: the people of set B are made up from its entries, and one label in two questions would tie an entry to the person it made."""
    asked = []
    for number, c, v in zip(_numbers(cases), cases, verdicts):
        if v.status == "review":
            people = {p.id: p for p in c.people}
            asked.append({"number": number, "mention": {k: x for k, x in c.mention.items() if k not in ("content_id", "seq")}, "candidates": [evidence.shown(x, people[x.id]) for x in v.candidates],
                          **({"note": v.why} if v.why else {})})
    if own_labels:
        behind = people_behind(cases, verdicts)
        for q in asked:
            for label, who in behind[q["number"]].items():
                q["candidates"][int(label[1:]) - 1]["who"] = label
                for c in q["candidates"]:
                    c["speaks_against"] = [re.sub(rf"\b{re.escape(who)}\b", label, x) for x in c["speaks_against"]]
    asked.sort(key=lambda q: q["number"])
    return {"of": sha256(json.dumps(asked, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16], "questions": asked}


INSTRUCTIONS = """

## The files

`{questions}` holds the questions. Write your answers to `{answers}`, one for each question:

    {{"of": "<the value of `of` in the questions>", "answers": [{{"number": 1234, "as": "same", "person": "<who>", "reason": "…", "quote": "…"}}]}}

`as` is `same`, `new`, `no-person` or `owner`; `person` stands only with `same`. Decide from the question alone: read no other file about these people,
no code and no website. Judge each question yourself; no script decides.
"""


def prepare_people() -> dict[str, Any]:
    fetched = fetch_works()
    works = read(_records_file())
    b, missing = cases_b(works)
    how = (config.repo_root() / ".agents/skills/person-matcher/references/review.md").read_text(encoding="utf-8").rstrip()
    out: dict[str, Any] = {"set": "people", "fetched": fetched}
    for name, cases in (("a", cases_a()), ("b", b)):
        q = questions(cases, judged(cases), own_labels=name == "b")
        asked, answers = people_dir() / f"set_{name}_questions.json", people_dir() / f"set_{name}_answers.json"
        _keep(asked, q)
        _keep(people_dir() / f"set_{name}_instructions.md", how + INSTRUCTIONS.format(questions=asked.name, answers=answers.name))
        out[f"set_{name}"] = {"cases": len(cases), "questions": len(q["questions"]), "of": q["of"], "file": str(asked), "answers": str(answers)}
    out["set_b"]["missing"] = len(missing)
    out["then"] = "an agent that has seen neither the matcher nor the truth answers; the answers of set A go to evals/baseline/<date>/people_a.json; fsh eval score people"
    return out


def _answers_file(name: str) -> Path:
    if name == "b":
        return people_dir() / "set_b_answers.json"
    recorded = sorted((evals_dir() / "baseline").glob("*/people_a.json"))
    return recorded[-1] if recorded else evals_dir() / "baseline" / "people_a.json"


def read_review(path: Path, q: dict[str, Any], behind: dict[int, dict[str, str]] | None = None) -> tuple[dict[int, dict[str, Any]] | None, str | None]:
    """The answers by number, or why this review does not count. `behind`: whom the labels of each question mean."""
    if not path.exists():
        return None, "there is no review yet"
    given = read(path)
    if given.get("of") != q["of"]:
        return None, "the review belongs to other questions than the matcher asks now"
    answers = {a["number"]: a for a in given["answers"]}
    if len(answers) != len(given["answers"]) or set(answers) != {x["number"] for x in q["questions"]}:
        return None, "the review does not answer every question once"
    wrong = 0
    for x in q["questions"]:
        a = answers[x["number"]]
        named = a.get("person") in {c["who"] for c in x["candidates"]} if a.get("as") == "same" else not a.get("person")
        quote = str(a.get("quote") or "").strip()
        wrong += not (a.get("as") in REVIEWED and named and str(a.get("reason") or "").strip() and (a["as"] == "owner" and not quote or quote and quote_in(quote, " ".join(_values(x)))))
    return (None, f"{wrong} answers have no reason, no quote from the question, or name nobody of the candidates") if wrong else (
        {n: {**a, "person": behind[n][a["person"]]} if behind and a["as"] == "same" else a for n, a in answers.items()}, None)


def _values(value: Any) -> Iterator[str]:
    if isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _values(v)
    elif value is not None:
        yield str(value)


def measure(cases: list[Case], verdicts: list[evidence.Verdict], answers: dict[int, dict[str, Any]] | None) -> dict[str, Any]:
    """The three numbers of one set. An outcome is the id of a person, `new`, `no-person`, or None while it waits for the owner."""
    outcome: list[str | None] = []
    for number, v in zip(_numbers(cases), verdicts):
        a = (answers or {}).get(number)
        outcome.append(v.person if v.status == "linked" else SOMEBODY_NEW if v.status == "new" else None if not a or a["as"] == "owner" else a["person"] if a["as"] == "same" else a["as"])
    alone = [(c, o) for c, v, o in zip(cases, verdicts, outcome) if v.status == "linked"]
    decided = [(c, o) for c, o in zip(cases, outcome) if o is not None]
    links = [(c, o) for c, o in decided if o not in (NOBODY, SOMEBODY_NEW)]
    known = [(c, o) for c, o in zip(cases, outcome) if c.truth not in (NOBODY, SOMEBODY_NEW)]

    def right(of: list[tuple[Case, str | None]]) -> dict[str, Any]:
        n = sum(c.truth == o for c, o in of)
        return {"right": n, "of": len(of), "share": _share(n, len(of))}

    out = {"cases": len(cases), "questions": sum(v.status == "review" for v in verdicts), "links_by_itself": right(alone)}
    if answers is not None:
        out |= {"after_review": right(decided), "links_after_review": right(links), "found": right(known), "left_to_the_owner": sum(a["as"] == "owner" for a in answers.values())}
    else:
        out["found_by_itself"] = right([(c, o if v.status == "linked" else None) for c, v, o in zip(cases, verdicts, outcome) if c.truth not in (NOBODY, SOMEBODY_NEW)])
    out["wrong"] = [{"case": c.id, "by_itself": v.status != "review"} for c, v, o in zip(cases, verdicts, outcome) if o is not None and o != c.truth]
    return out


PEOPLE_TARGETS = {"links_by_itself": 0.98, "after_review": 0.95, "links_after_review": 0.95, "found": 0.85}


def score_people() -> dict[str, Any]:
    """Both sets, each on its own, and what stands between them and the targets."""
    report: dict[str, Any] = {"set": "people", "sets": {}, "not_met": []}
    works = read(_records_file()) if _records_file().exists() else None
    if works is None:
        report["not_met"].append("set b: its records are not here; `fsh eval prepare people` fetches them once")
    for name in ("a", "b") if works is not None else ("a",):
        cases, missing = (cases_a(), []) if name == "a" else cases_b(works or {})
        verdicts = judged(cases)
        answers, why = read_review(_answers_file(name), questions(cases, verdicts, own_labels=name == "b"), people_behind(cases, verdicts) if name == "b" else None)
        got = measure(cases, verdicts, answers)
        if name == "b":
            got |= {"missing": len(missing), "missing_entries": missing, "author_id": author_ids_right(works or {})}
            if len(missing) > MOST_MISSING:
                report["not_met"].append(f"set b: {len(missing)} entries are missing, more than {MOST_MISSING}")
        if why:
            got["review"] = why
            report["not_met"].append(f"set {name}: {why}")
        got["targets"] = {}
        for number, target in PEOPLE_TARGETS.items():
            if number in got:
                met = got[number]["share"] is not None and got[number]["right"] >= target * got[number]["of"]
                got["targets"][number] = {"target": f">= {target}", "met": met}
                if not met:
                    report["not_met"].append(f"set {name}: {number} {got[number]['right']} of {got[number]['of']}, the target is {target}")
        report["sets"][name] = got
    return report


def _quietly(work: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """An error of its own may quote a record of set B, so only its kind is told."""
    try:
        return work()
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise CliError("INTERNAL", f"a file of the set people cannot be read ({type(e).__name__})", "run `fsh eval prepare people` again; remove a damaged file yourself") from None


# --- CLI ------------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    output.begin()
    output.setup_logging(config.log_level())
    p = argparse.ArgumentParser(prog="fsh eval")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prepare")
    a.add_argument("set", choices=(*SETS, "people"))
    a.add_argument("--out", help="required, but for `people`: that set has its own folder in the home folder")
    b = sub.add_parser("score")
    b.add_argument("set", choices=(*SETS, "people"))
    b.add_argument("--outputs", help="the folder with the agent's outputs; required, but for `people`")
    b.add_argument("--out")
    b.add_argument("--check", action="store_true", help="people only: fail when a target is missed, or when the records of set B or a review are not there")
    b.add_argument("--search-mode", default="lexical", choices=["lexical", "semantic", "hybrid"], help="search set only; semantic/hybrid embed the fixture with the configured model")
    c = sub.add_parser("run")
    c.add_argument("--all", action="store_true")
    c.add_argument("--out")
    try:
        args = p.parse_args(argv if argv is not None else sys.argv[1:])
    except SystemExit as e:  # argparse already printed usage
        raise
    command = f"eval.{args.cmd}"

    def run() -> Result:
        if args.cmd in ("prepare", "score") and args.set == "people":
            if args.cmd == "prepare":
                if args.out:
                    raise CliError("USAGE", "the set people has its own folder in the home folder: no --out")
                return Result(_quietly(prepare_people))
            rep = _quietly(score_people)
            if args.out:
                Path(config.resolve_path(args.out)).write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
            if args.check and rep["not_met"]:
                raise CliError("VALIDATION_ERROR", f"{len(rep['not_met'])} things are not as they should be", details=[*({"path": "/", "problem": p} for p in rep["not_met"]), rep["sets"]])
            return Result(rep)
        if args.cmd != "run" and (getattr(args, "check", False) or not (args.out if args.cmd == "prepare" else args.outputs)):
            raise CliError("USAGE", f"{args.set} needs {'--out' if args.cmd == 'prepare' else '--outputs and takes no --check'}")
        if args.cmd == "prepare":
            return Result(prepare(args.set, config.resolve_path(args.out)))
        if args.cmd == "score":
            outputs = config.resolve_path(args.outputs)
            rep = with_targets(score_search(outputs, args.search_mode) if args.set == "search" else SCORERS[args.set](outputs))
            if args.out:
                Path(config.resolve_path(args.out)).write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
            return Result(rep)
        steps = [{"set": s, "cases": len(case_files(s)), "steps": [f"fsh eval prepare {s} --out data/work/<run>/eval_inputs/",
                 "write the outputs with the CURRENT skill instructions into data/work/<run>/eval_outputs/",
                 f"fsh eval score {s} --outputs data/work/<run>/eval_outputs/ --out data/work/<run>/eval_{s}.json"]} for s in SETS if case_files(s)]
        steps.append({"set": "people", "cases": 700, "steps": ["fsh eval prepare people", "an agent that has seen neither the matcher nor the truth answers the questions", "fsh eval score people --check"]})
        return Result({"sets": steps, "note": "eval never calls an LLM; you (the agent) produce the outputs"})

    output.run_command(command, run)


if __name__ == "__main__":
    main()
