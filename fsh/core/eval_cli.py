"""`fsh eval prepare|score|run` (specs/06-explore-improve-eval.md §3). Scripts never call an LLM (ADR-002):
the harness agent produces the outputs, these functions only prepare inputs and score outputs deterministically."""

from __future__ import annotations

import logging
import json
import os
import random
import re
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, NamedTuple

from fsh.commands._help import Parser
from fsh.core import audit, cards as cards_mod, config, content as content_mod, evidence, migrations, output, persons
from fsh.core.db import Connection, connect, fill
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


HEAD_RE = re.compile(r'^CONTENT \S+ \| [^|]* \| "(.*)" \| *(\d{4}-\d{2}-\d{2})? *$')
NO_NAME = re.compile(r"(score -?\d+|\?|)$")


def written_by(view: str) -> dict[int, str]:
    """Who wrote or said each segment, as the text view says it: `speaker X`, or the name behind the number of a comment or a message."""
    out = {}
    for line in view.splitlines():
        if m := LINE_RE.match(line):
            bits = [b.strip() for b in m.group(2).split(" | ")]
            said = next((b.removeprefix("speaker ") for b in bits if b.startswith("speaker ")), bits[1] if len(bits) > 1 and bits[0].startswith(("comment ", "message ")) else "")
            if not NO_NAME.match(said):
                out[int(m.group(1))] = said
    return out


def text_of(case: Mapping[str, Any]) -> dict[str, Any]:
    """The text of a card case in the form in which a session on a store of its own gets it (`fsh/agent/trial.py`): the record, who wrote each segment, who is known to
    appear, and the cards that the store holds before."""
    view, cid = case["chunk_view"], case["content_id"]
    head = next((m for line in view.splitlines() if (m := HEAD_RE.match(line))), None)
    cast = case.get("cast") or []
    by = {str(p[k]).lstrip("@"): p["person_id"] for p in cast if p.get("person_id") for k in ("name", "handle", "person_id") if p.get(k)}
    segments, speakers = [], {}
    wrote, spoken = written_by(view), {int(m.group(1)) for line in view.splitlines() if (m := LINE_RE.match(line)) and "| speaker " in line}
    for s in parse_chunk_view(view):
        who = wrote.get(s["seq"])
        if who and (person := by.get(who.lstrip("@"))):
            speakers[s["seq"]] = person
        segments.append({"seq": s["seq"], "kind": s["kind"], "locator": {}, "text": s["text"], **({} if not who else {"speaker_hint": who} if s["seq"] in spoken else {"author": {"handle": who}})})
    plat = cid.split(":")[0]
    record = {"id": cid, "platform": plat, "content_type": CONTENT_TYPE.get(plat, "post"), "fetch_method": "eval-fixture", "title": (head and head.group(1)) or None, "published_at": head and head.group(2), "segments": segments}
    return {"content": record, "speakers": speakers, "people": [{k: p.get(k) or p["person_id"] for k in ("person_id", "name", "role")} for p in cast if p.get("person_id")], "stored": case.get("stored") or []}


def text_of_dedup(case: Mapping[str, Any]) -> dict[str, Any]:
    """A case of `dedup` has no text: one is made from the claim and the conditions of its new card."""
    card = case["new_card"]
    said = f"{card['subject']}: {card['claim']}" + "".join(f"\nCondition: {c}" for c in card.get("conditions", []))
    return {"content": {"id": "web:00000000000000de", "platform": "web", "content_type": "post", "fetch_method": "eval-fixture", "title": None, "published_at": None, "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": said}]},
            "speakers": {}, "people": [], "stored": case["candidates"]}


def key_of_dedup(case: Mapping[str, Any]) -> dict[str, Any]:
    return {"cards": [{"decision": case["expected_decision"], **({"target": t} if (t := case.get("expected_target")) else {})}]}


def scratch_db(root: Path) -> Connection:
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
    """Only what the key names is asked: that of a `dedup` case names none of it."""
    if any(field in expected and not _accepts(expected[field], produced.get(field)) for field in ("kind", "category", "action")):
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
        fill(conn, fixture.read_text(encoding="utf-8"))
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


# --- people: who said it (FSH-08, FSH-23) ---------------------------------------------------------------
# How each number is computed stands in evals/README.md. Of set B, names, iDs and records stay in the home folder of the user: what this part prints
# or raises about it holds counts, and ids that stand in set_b_ids.json. Of set C it prints and raises counts only: who changes the rule learns no case of it.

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
    text: dict[str, Any] = {}  # what the question shows of the text; only read
    group: str = ""
    settled: bool | None = None  # set C says it: False when nobody can tell who is meant, so the right answer is `owner`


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


def _invented(name: str) -> list[Case]:
    """Set A or C. Of a mention only `mention` goes into a question."""
    given = read(evals_dir() / "people" / f"set_{name}.json")
    people = [evidence.person(p) for p in given["people"]]
    return [Case(m["id"], m["mention"], people, m["person"] or (NOBODY if m["group"] == "company_or_channel" else SOMEBODY_NEW), group=m["group"], settled=m.get("settled")) for m in given["mentions"]]


def cases_a() -> list[Case]:
    return _invented("a")


def cases_c() -> list[Case]:
    return _invented("c")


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
        others = list(dict.fromkeys(o["name"] for i, o in enumerate(everybody) if i != place and o.get("name")))[:persons.MOST_OTHERS]
        # Both fields always: one that stands in some questions only would be a hint of its own.
        cases.append(Case(f"{work}/{place}", m, [evidence.person(k) for k in known.values()], p["id"] if p else SOMEBODY_NEW, frozenset(beside), tuple(topics), {"topics": topics[:12], "others": others}))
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


def _numbers(name: str, cases: list[Case]) -> list[int]:
    """Drawn once for every case of a set, so a question says nothing about its place in the set, and keeps its number when another one falls away."""
    return random.Random(f"numbers {name} {PEOPLE_SEED}").sample(range(1000, 10000), len(cases))


def people_behind(name: str, cases: list[Case], verdicts: list[evidence.Verdict]) -> dict[int, dict[str, str]]:
    """The person behind each label of a question: c1 is the first candidate. This key is never written down."""
    return {n: {f"c{i}": c.id for i, c in enumerate(v.candidates, 1)} for n, v in zip(_numbers(name, cases), verdicts) if v.status == "review"}


def questions(name: str, cases: list[Case], verdicts: list[evidence.Verdict]) -> dict[str, Any]:
    """What `fsh review list --type person` would show, without anything that tells the case or the truth. A label holds in one question only: the people of set B
    are made up from its entries, so one label in two questions would tie an entry to the person it made, and the ids of sets A and C are written for a reader."""
    asked = []
    for number, c, v in zip(_numbers(name, cases), cases, verdicts):
        if v.status == "review":
            people = {p.id: p for p in c.people}
            q = {"number": number, "mention": {k: x for k, x in c.mention.items() if k not in ("content_id", "seq")}, "candidates": [evidence.shown(x, people[x.id]) for x in v.candidates],
                 **({"text": c.text} if c.text else {}), **({"note": v.why} if v.why else {})}
            label = {x.id: f"c{i}" for i, x in enumerate(v.candidates, 1)}
            for x in q["candidates"]:
                x["who"] = label[x["who"]]
                x["speaks_against"] = [_labelled(t, label, people) for t in x["speaks_against"]]
            asked.append(q)
    asked.sort(key=lambda q: q["number"])
    return {"of": sha256(json.dumps(asked, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16], "questions": asked}


def _labelled(text: str, label: dict[str, str], people: dict[str, evidence.Person]) -> str:
    """The ids of people in what speaks against somebody, each as its label."""
    return re.sub(r"[\w-]+", lambda m: label.get(m[0], "somebody else") if m[0] in people else m[0], text)


INSTRUCTIONS = """

## The files

`{questions}` holds the questions. Write your answers to `{answers}`, one for each question, as one JSON object:

    {{"of": "<the value of `of` in the questions>", "answers": [{{"number": 1234, "as": "same", "person": "c1", "ground": "detail", "quote": "…", "reason": "…"}}]}}

`number` takes the place of `id`; no question here is about one appearance or one link, so `not-same` does not occur. The review counts only when every number stands there
once, `person` is a `who` of that question, `ground` is a word for that answer, and the quote stands word for word in one candidate, in the mention or in `text`.

Decide from the question alone: read no other file about these people, no code and no website. Judge each question yourself; no script decides.
"""


def prepare_people() -> dict[str, Any]:
    fetched = fetch_works()
    works = read(_records_file())
    b, missing = cases_b(works)
    how = (config.repo_root() / "skills/fsh-people/session/review.md").read_text(encoding="utf-8").rstrip()
    out: dict[str, Any] = {"set": "people", "fetched": fetched}
    asked = {name: questions(name, cases, judged(cases)) for name, cases in (("a", cases_a()), ("b", b), ("c", cases_c()))}
    if given_away(asked["b"], works):
        raise CliError("INTERNAL", "a question of set b would hold a hidden iD: nothing was written")
    for name, q in asked.items():
        file, answers = people_dir() / f"set_{name}_questions.json", people_dir() / f"set_{name}_answers.json"
        page = people_dir() / f"set_{name}_instructions.md"
        _keep(file, q)
        _keep(page, how + INSTRUCTIONS.format(questions=file.name, answers=answers.name))
        out[f"set_{name}"] = {"questions": len(q["questions"]), "of": q["of"], "file": str(file), "page": str(page), "answers": str(answers)}
    out["set_b"]["missing"] = len(missing)
    out["then"] = "an agent that has seen neither the matcher nor the truth answers; the answers of sets A and C go to evals/baseline/<date>/people_a.json and people_c.json; fsh eval score people"
    return out


def given_away(asked: dict[str, Any], works: dict[str, Any]) -> int:
    """How many of the iDs that have to stay hidden stand in these questions."""
    def hidden(value: Any, inside: bool = False) -> Iterator[str]:
        if isinstance(value, dict):
            for k, v in value.items():
                yield from hidden(v, inside or k in HIDDEN)
        elif isinstance(value, list):
            for v in value:
                yield from hidden(v, inside)
        elif inside and value:
            yield from re.findall(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", str(value).upper())
    text = json.dumps(asked, ensure_ascii=False).upper()
    return sum(i in text or i.replace("-", "") in text for i in set(hidden(works)))


def _answers_file(name: str) -> Path:
    if name == "b":
        return people_dir() / "set_b_answers.json"
    recorded = sorted((evals_dir() / "baseline").glob(f"*/people_{name}.json"))
    return recorded[-1] if recorded else evals_dir() / "baseline" / f"people_{name}.json"


def unusable(question: Mapping[str, Any], a: Mapping[str, Any]) -> str | None:
    """Why this answer to this question is not taken, as `persons.decide` would not take it from an agent. A candidate stands there under `who`."""
    said, of_a_row = a.get("as"), question.get("about") in ("appearance", "link")
    if said not in REVIEWED and not (said == "not-same" and of_a_row):
        return "this is no answer to this question"
    if a.get("person") not in {c["who"] for c in question["candidates"]} if said in ("same", "not-same") else a.get("person"):
        return "`same` names a candidate of the question, the other answers name nobody"
    if a.get("ground") not in evidence.GROUNDS.get(said, ()) and not (said == "owner" and not a.get("ground")):
        return f"`{said}` needs a ground: {', '.join(evidence.GROUNDS.get(said, ())) or 'none, leave it out'}"
    quote = str(a.get("quote") or "").strip()
    if not str(a.get("reason") or "").strip() or not (said == "owner" and not quote or quote and any(quote_in(quote, t) for t in persons.quotable(dict(question)))):
        return "an answer needs a reason, and a quote that stands word for word in the question"
    return None


def read_review(path: Path, q: dict[str, Any], behind: dict[int, dict[str, str]]) -> tuple[dict[int, dict[str, Any]] | None, str | None]:
    """The answers by number, or why this review does not count. `behind`: whom the labels of each question mean."""
    if not path.exists():
        return None, "there is no review yet"
    given = read(path)
    if given.get("of") != q["of"]:
        return None, "the review belongs to other questions than the matcher asks now"
    answers = {a["number"]: a for a in given["answers"]}
    if len(answers) != len(given["answers"]) or set(answers) != {x["number"] for x in q["questions"]}:
        return None, "the review does not answer every question once"
    wrong = sum(unusable(x, answers[x["number"]]) is not None for x in q["questions"])
    return (None, f"{wrong} answers have no reason, no ground, no quote from the question, or name nobody of the candidates") if wrong else (
        {n: {**a, "person": behind[n][a["person"]]} if a["as"] == "same" else a for n, a in answers.items()}, None)


def _right(c: Case, outcome: str | None) -> bool:
    """Where nobody can tell who is meant, only the open question is right: a guess is wrong, also when it hits."""
    return outcome is None if c.settled is False else outcome == c.truth


def measure(name: str, cases: list[Case], verdicts: list[evidence.Verdict], answers: dict[int, dict[str, Any]] | None) -> dict[str, Any]:
    """The numbers of one set. An outcome is the id of a person, `new`, `no-person`, or None while it is open. The first numbers take every answer of the reviewer at
    its word: they say how good the answers are. `take_effect` and what follows say what the database does with them."""
    given = [(answers or {}).get(number) for number in _numbers(name, cases)]
    outcome = [v.person if v.status == "linked" else SOMEBODY_NEW if v.status == "new" else None if not a or a["as"] == "owner" else a["person"] if a["as"] == "same" else a["as"] for v, a in zip(verdicts, given)]
    done = list(zip(cases, verdicts, given, outcome))

    def right(of: Iterable[tuple[Case, str | None]]) -> dict[str, Any]:
        of = list(of)
        n = sum(_right(c, o) for c, o in of)
        return {"right": n, "of": len(of), "share": _share(n, len(of))}

    links = [(c, o) for c, _, _, o in done if o not in (None, NOBODY, SOMEBODY_NEW)]
    known = [(c, v, o) for c, v, _, o in done if c.truth not in (NOBODY, SOMEBODY_NEW)]
    out: dict[str, Any] = {"cases": len(cases), "questions": sum(v.status == "review" for v in verdicts), "links_by_itself": right((c, o) for c, v, _, o in done if v.status == "linked")}
    if answers is None:
        out["found_by_itself"] = right((c, o if v.status == "linked" else None) for c, v, o in known)
    else:
        every = any(c.settled is not None for c in cases)  # a set that says which cases can be settled counts all of them
        out |= {"after_review": right((c, o) for c, _, _, o in done if every or o is not None), "links_after_review": right(links)}
        if not every:
            out["found"] = right((c, o) for c, _, o in known)
        effect = [(c, a, o) for c, v, a, o in done if v.status == "review" and a and a["as"] in evidence.ALONE and not evidence.tied(c.mention, c.people)]
        wait = [(c, a, o) for c, v, a, o in done if v.status == "review" and a and not any(a is b for _, b, _ in effect)]
        settled = right((c, o) for c, _, o in effect)
        out |= {"settled_by_agents": settled, "links_by_agents": sum(a["as"] == "same" for _, a, _ in effect), "left_to_the_owner": len(wait), "of_them_without_a_proposal": sum(a["as"] == "owner" for _, a, _ in wait),
                "proposals": {what: right((c, o) for c, a, o in wait if a["as"] == what) for what in ("same", "new", "no-person")},
                "wrong_by_agents": {"a_known_person": sum(c.settled is not False and c.truth not in (NOBODY, SOMEBODY_NEW) for c, _, o in effect if not _right(c, o)),
                                    "no_person": sum(c.settled is not False and c.truth == NOBODY for c, _, o in effect if not _right(c, o)), "nobody_can_tell": sum(c.settled is False for c, _, _ in effect)}}
        if every:
            out["groups"] = {g: {"cases": sum(c.group == g for c in cases), "right": sum(_right(c, o) for c, _, _, o in done if c.group == g), "left_open": sum(o is None for c, _, _, o in done if c.group == g),
                                 "links": right((c, o) for c, o in links if c.group == g), "settled_by_agents": right((c, o) for c, _, o in effect if c.group == g)} for g in sorted({c.group for c in cases})}
    if name != "c":
        out["wrong"] = [{"case": c.id, "by_itself": v.status != "review"} for c, v, _, o in done if o is not None and not _right(c, o)]
    return out


PEOPLE_TARGETS = {"links_by_itself": 0.98, "after_review": 0.95, "links_after_review": 0.95, "found": 0.85}
C_TARGETS = ("after_review", "links_after_review")  # a condition for links by agents: a miss is printed and blocks nothing (issue 20)


def score_people() -> dict[str, Any]:
    """Each set on its own, and what stands between them and the targets."""
    report: dict[str, Any] = {"set": "people", "sets": {}, "not_met": [], "missed_on_set_c": []}
    works = read(_records_file()) if _records_file().exists() else None
    if works is None:
        report["not_met"].append("set b: its records are not here; `fsh eval prepare people` fetches them once")
    settled = []
    for name in ("a", "b", "c") if works is not None else ("a", "c"):
        cases, missing = cases_b(works or {}) if name == "b" else (_invented(name), [])
        verdicts = judged(cases)
        answers, why = read_review(_answers_file(name), questions(name, cases, verdicts), people_behind(name, cases, verdicts))
        got = measure(name, cases, verdicts, answers)
        if name == "b":
            got |= {"missing": len(missing), "missing_entries": missing, "author_id": author_ids_right(works or {})}
            if len(missing) > MOST_MISSING:
                report["not_met"].append(f"set b: {len(missing)} entries are missing, more than {MOST_MISSING}")
        if why:
            got["review"] = why
            report["not_met"].append(f"set {name}: {why}")
        else:
            settled.append(got["settled_by_agents"])
            if got["links_by_agents"]:
                report["not_met"].append(f"set {name}: {got['links_by_agents']} links by agents, and there may be none")
        got["targets"] = {}
        for number, target in PEOPLE_TARGETS.items():
            if number in got and (name != "c" or number in C_TARGETS):
                met = got[number]["share"] is not None and got[number]["right"] >= target * got[number]["of"]
                got["targets"][number] = {"target": f">= {target}", "met": met}
                if not met:
                    report["missed_on_set_c" if name == "c" else "not_met"].append(f"set {name}: {number} {got[number]['right']} of {got[number]['of']}, the target is {target}")
        report["sets"][name] = got
    if len(settled) == 3:
        n, wrong = sum(x["of"] for x in settled), sum(x["of"] - x["right"] for x in settled)
        most = audit.most_wrong(n)
        report["take_effect"] = {"answers": n, "wrong": wrong, "wrong_at_most": most, "met": most is not None and wrong <= most}
        if not report["take_effect"]["met"]:
            report["not_met"].append(f"{wrong} of {n} answers that take effect without the owner are wrong; that many may be: {most if most is not None else 'too few answers to say'}")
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
    p = Parser(prog="fsh eval")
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
        steps.append({"set": "people", "cases": 900, "steps": ["fsh eval prepare people", "an agent that has seen neither the matcher nor the truth answers the questions", "fsh eval score people --check"]})
        return Result({"sets": steps, "note": "eval never calls an LLM; you (the agent) produce the outputs"})

    output.run_command(command, run)


if __name__ == "__main__":
    main()
