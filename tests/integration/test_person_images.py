"""Person avatars: download, validation by bytes, content-addressed storage, primary rules, source icons, merge (specs/12-person-images.md)."""

from __future__ import annotations

import io

import httpx
import pytest

from fsh.core import content, person_merge, persons
from fsh.core.output import CliError


def png(color=(200, 30, 30), size=(64, 48)) -> bytes:
    import random
    from PIL import Image
    rnd = random.Random(sum(color))
    im = Image.new("RGB", size, color)
    im.putdata([tuple((c + rnd.randint(0, 40)) % 256 for c in color) for _ in range(size[0] * size[1])])  # noise: real avatars are not flat
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


@pytest.fixture
def web(net):
    routes = {"https://img.example/a.png": (200, "image/png", png()), "https://img.example/b.png": (200, "image/png", png((10, 200, 10))),
              "https://img.example/page.html": (200, "text/html", b"<html>nope</html>" * 20), "https://img.example/fake.png": (200, "image/png", b"not really an image" * 20)}

    def handler(req: httpx.Request) -> httpx.Response:
        code, ctype, body = routes.get(str(req.url), (404, "text/plain", b"x"))
        return httpx.Response(code, headers={"content-type": ctype}, content=body)

    net.answer(handler)
    return routes


@pytest.fixture
def person(conn, run_id):
    persons.upsert(conn, {"id": "example-owner", "canonical_name": "Example Owner"}, run_id)
    return "example-owner"


def test_download_stores_a_content_addressed_file_and_sets_the_primary_avatar(conn, run_id, repo, person, web):
    r = persons.image_add(conn, person, run_id, url="https://img.example/a.png", platform="x")
    assert r["new"] and r["primary"] and (r["width"], r["height"]) == (64, 48)
    assert (repo / r["path"]).read_bytes() == web["https://img.example/a.png"][2] and r["path"].startswith("data/media/persons/example-owner/")
    p = persons.get(conn, person)
    assert p["avatar_path"] == r["path"] and p["avatar_sha256"] == r["sha256"] and p["avatar_mime"] == "image/png" and len(p["images"]) == 1
    # the same picture again changes nothing; a second picture does not steal the primary slot
    assert persons.image_add(conn, person, run_id, url="https://img.example/a.png")["new"] is False
    r2 = persons.image_add(conn, person, run_id, url="https://img.example/b.png", platform="youtube")
    assert r2["new"] and not r2["primary"] and persons.get(conn, person)["avatar_path"] == r["path"]
    assert persons.image_add(conn, person, run_id, url="https://img.example/b.png", primary=True)["primary"]
    assert persons.get(conn, person)["avatar_path"] == r2["path"]


def test_only_real_images_are_accepted(conn, run_id, person, web):
    for url in ("https://img.example/page.html", "https://img.example/fake.png"):
        with pytest.raises(CliError) as e:
            persons.image_add(conn, person, run_id, url=url)
        assert e.value.code == "VALIDATION_ERROR"
    with pytest.raises(CliError) as e:
        persons.image_add(conn, person, run_id, url="https://img.example/missing.png")
    assert e.value.code == "NOT_FOUND"
    with pytest.raises(CliError):
        persons.image_add(conn, person, run_id)  # neither url nor file
    assert persons.image_list(conn, person) == []


def test_local_file(conn, run_id, person, tmp_path):
    f = tmp_path / "me.png"
    f.write_bytes(png())
    assert persons.image_add(conn, person, run_id, file=str(f), kind="photo")["kind"] == "photo"
    assert persons.get(conn, person)["avatar_path"] is None  # a photo is not an avatar


def test_fetch_uses_person_and_source_urls_and_reports_errors(conn, run_id, person, web):
    conn.execute("UPDATE persons SET avatar_url = 'https://img.example/a.png' WHERE id = ?", (person,))
    content.upsert_source(conn, {"id": "youtube:channel:UCexample0000000000000000", "title": "Example", "avatar_url": "https://img.example/b.png"})
    content.upsert_source(conn, {"id": "x:user:example", "title": "x", "avatar_url": "https://img.example/fake.png"})
    for source in ("youtube:channel:UCexample0000000000000000", "x:user:example"):
        got = persons.add_appearance(conn, {"person_id": person, "source_id": source, "role": "owner", "match_confidence": 0.95, "evidence": "the profile says so", "quote": source}, run_id)
        assert got["match_status"] == "needs_review", got
        persons.decide(conn, got["review_id"], "same", "it is theirs", person=person, by="owner")
    res = persons.image_fetch(conn, person, run_id)
    assert len(res["stored"]) == 2 and [e["url"] for e in res["errors"]] == ["https://img.example/fake.png"]
    assert persons.image_fetch(conn, person, run_id)["already_stored"] == 2
    assert persons.image_fetch(conn, "example-owner", run_id)["errors"][0]["code"] == "VALIDATION_ERROR"


def test_merge_moves_images_and_the_avatar(conn, run_id, person, web):
    persons.upsert(conn, {"id": "example-dup", "canonical_name": "Example Dup"}, run_id)
    persons.image_add(conn, "example-dup", run_id, url="https://img.example/b.png")
    person_merge.merge(conn, "example-dup", person, run_id, "owner")
    p = persons.get(conn, person)
    assert len(p["images"]) == 1 and p["avatar_path"]
    assert persons.image_list(conn, "example-dup")[0]["person_id"] == person  # resolve_id follows the merge


def test_persons_carry_profession_affiliation_and_external_ids(conn, run_id):
    from fsh.core import persons
    persons.upsert(conn, {"id": "jane-professor", "canonical_name": "Jane Professor", "profession": "academic", "affiliation": "Example University", "domains": "asset pricing, macro",
                          "relevance": "publishes on the equity premium", "external_ids": {"orcid": "0000-0000-0000-0001", "openalex": "A1"}}, run_id)
    persons.upsert(conn, {"id": "pat-pm", "canonical_name": "Pat PM", "profession": "portfolio_manager"}, run_id)
    got = persons.get(conn, "jane-professor")
    assert got["profession"] == "academic" and got["external_ids"] == {"orcid": "0000-0000-0000-0001", "openalex": "A1"} and got["affiliation"] == "Example University"
    assert [p["id"] for p in persons.list_persons(conn, profession="academic")] == ["jane-professor"]
    assert {p["id"] for p in persons.list_persons(conn)} == {"jane-professor", "pat-pm"}
    from fsh.core.output import CliError
    import pytest
    with pytest.raises(CliError):
        persons.upsert(conn, {"id": "bad-one", "canonical_name": "Bad One", "profession": "wizard"}, run_id)
    persons.upsert(conn, {"id": "jane-professor", "affiliation": "Other University", "canonical_name": "Jane Professor"}, run_id)  # update keeps the rest
    assert persons.get(conn, "jane-professor")["profession"] == "academic"


def test_person_links_need_evidence_dedupe_by_url_and_feed_aliases(conn, run_id):
    from fsh.core import persons
    persons.upsert(conn, {"id": "ann-analyst", "canonical_name": "Ann Analyst"}, run_id)
    persons.upsert(conn, {"id": "bob-other", "canonical_name": "Bob Other", "aliases": [{"alias": "@taken", "platform": "x"}]}, run_id)
    with pytest.raises(CliError) as e:
        persons.link_add(conn, {"person_id": "ann-analyst", "url": "https://x.com/ann", "kind": "social", "platform": "x", "handle": "@ann"}, run_id)
    assert any(d["path"] == "/evidence" for d in e.value.details)
    with pytest.raises(CliError):
        persons.link_add(conn, {"person_id": "ann-analyst", "url": "ann.example", "kind": "social", "evidence": "x"}, run_id)
    ok = persons.link_add(conn, {"person_id": "ann-analyst", "url": "https://x.com/ann/", "kind": "social", "platform": "x", "handle": "@ann", "evidence": "linked from her site", "quote": "ann", "ground": "link"}, run_id)
    assert ok["status"] == "created" and ok["match_status"] == "needs_review" and "alias_added" not in ok  # an agent proposes
    persons.decide(conn, ok["review_id"], "same", "it is hers", person="ann-analyst", by="owner")
    assert {"alias": "@ann", "platform": "x"} in persons.get(conn, "ann-analyst")["aliases"]
    again = persons.link_add(conn, {"person_id": "ann-analyst", "url": "https://x.com/ann", "kind": "social", "platform": "x", "handle": "@ann", "evidence": "linked from her site", "label": "X"}, run_id)
    assert again["status"] == "updated" and again["link_id"] == ok["link_id"]
    clash = persons.link_add(conn, {"person_id": "ann-analyst", "url": "https://x.com/taken", "kind": "social", "platform": "x", "handle": "@taken", "evidence": "guess", "confidence": 0.5}, run_id)
    assert "alias_conflict" not in clash  # needs_review links do not create aliases at all
    low = persons.get(conn, "ann-analyst")["links"]
    assert [l["match_status"] for l in low] == ["confirmed", "needs_review"] or {l["match_status"] for l in low} == {"confirmed", "needs_review"}
    person_merge.merge(conn, "ann-analyst", "bob-other", run_id, "owner")
    assert len(persons.link_list(conn, "bob-other")) == 2
