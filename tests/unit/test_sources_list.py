"""`config/sources.yaml`: what it holds, and that a mistake in it never opens anything."""

from __future__ import annotations

import pytest
import yaml

from fsh.core import config, sources
from fsh.core.output import CliError

GOOD = """
site: {class: own, hosts: [site.example], login: needed, steps: 20, open: [], controls: [], reads: [], read_on: 2026-12-25}
feed: {class: open, hosts: [feed.example], robots: true, fast: {min_gap_ms: 1000, per_day: 5}}
page: {class: open, hosts: ["*"], per: host, robots: true, fast: {min_gap_ms: 5000, per_day: 200}}
"""


def test_the_list_of_this_package():
    e = sources.entries()
    assert (e["arxiv"].fast.min_gap_ms, e["arxiv"].fast.per_day) == (15000, 1000) and (e["page"].fast.min_gap_ms, e["page"].fast.per_day, e["page"].per_host) == (5000, 200, True)
    assert e["stackexchange"].fast.per_day == 300 and e["github"].fast.per_hour == 60
    assert all(not x.reads and x.steps in (20, 60) for x in e.values() if x.own and x.name != "invented")
    with_steps = {"youtube", "reddit", "substack", "x", "linkedin", "facebook"}  # `test_steps_pages.py` looks at these
    assert all(not x.open and not x.controls and not x.find and not x.never and not x.session for x in e.values() if x.own and x.name not in with_steps | {"invented"})
    assert all(x.terms.startswith("https://") and x.read_on for x in e.values() if x.quote and x.name != "invented")


def test_no_setting_names_another_list(monkeypatch, tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "migrations").mkdir()
    (tmp_path / "config" / "sources.yaml").write_text('page: {class: open, hosts: ["*"], per: host, robots: true, fast: {min_gap_ms: 1, per_day: 9}}')
    for name in ("FINSOCNET_ROOT", "FSH_HOME", "FSH_SOURCES"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert config.repo_root() == tmp_path and sources.entries()["x"].own


@pytest.mark.parametrize(("old", "new", "why"), [
    ("login: needed, ", "", "`login` and `read_on` are missing"), ("steps: 20", "steps: 201", "1 to 200"), ("steps: 20", "steps: true", "1 to 200"), ("steps: 20", "steps: 0", "1 to 200"), ("steps: 20, ", "", "1 to 200"),
    ("class: own", "class: Own", "open or own"), ("class: own, ", "", "open or own"), ("login: needed", "login: needed, robot: 1", "unknown field `robot`"), ("read_on: 2026-12-25", "read_on: yesterday", "must be a day"),
    ("[site.example]", "[Site.example]", "not the name of a host"), ("[site.example]", "[]", "`hosts` is missing"), ("[site.example]", "site.example", "list of texts"), ("[site.example]", '["*"]', "not the name of a host"),
    ("[site.example]", "[feed.example]", "belongs to"), ("robots: true", "robots: false", "`robots` must be true"), ("robots: true", "robots: yes please", "`robots` must be true"), ("per_day: 5", "per_day: 5, per_week: 1", "unknown field `per_week`"),
    ("per_day: 5", "per_day: 0", "`per_day`"), ("min_gap_ms: 1000, ", "", "`min_gap_ms`"), (", fast: {min_gap_ms: 1000, per_day: 5}", "", "`fast` is missing"), ("feed: {", "site: {", "twice"), ("per: host, ", "", "every other host"),
    ("feed: {class: open", "feed: {class: open, login: x", "unknown field `login`"), (GOOD, "- a", "no entries"), (GOOD, "", "no entries"), (GOOD, "a: [", "sources.yaml"), ("site: {class: own", "site: {class: own, class: open", "twice"),
])
def test_a_mistake_refuses_the_whole_list(old, new, why):
    assert len(sources.parse(GOOD)) == 3
    text = GOOD.replace(old, new, 1)
    assert text != GOOD
    with pytest.raises(CliError, match=why) as e:
        sources.parse(text)
    assert e.value.code == "VALIDATION_ERROR" and "reads nothing until" in e.value.hint


def with_field(field: str) -> str:
    return GOOD.replace("reads: [], ", "", 1).replace("login: needed", f"login: needed, {field}", 1)


@pytest.mark.parametrize(("field", "why"), [
    ("session: sid", "list of texts"), ("session: ['a b']", "not the name of a cookie"), ("session: [1]", "list of texts"),
    ("find: 'http://site.example/s?q={words}'", "`find` must be"), ("find: 'https://site.example/s'", "`find` must be"), ("find: 'https://other.example/s?q={words}'", "`find` must be"),
    ("find: 'https://site.example.other.example/s?q={words}'", "`find` must be"), ("find: 'https://site.example/{words}/{words}'", "`find` must be"),
    ("never: [chat]", "neither the path of a page nor a part"), ("never: ['/a b']", "neither the path of a page nor a part"),
    ("reads: ['https://site.example/api']", "must be a list of method"), ("reads: [{method: POST, address: 'https://site.example/api', field: op}]", "belong together"),
    ("reads: [{method: DELETE, address: 'https://site.example/api', field: op, is: Read}]", "must be POST"), ("reads: [{method: POST, address: 'https://other.example/api', field: op, is: Read}]", "on a host of the entry"),
    ("reads: [{method: POST, address: 'https://site.example/api', field: op, is: '['}]", "no pattern"), ("reads: [{method: POST, address: 'https://site.example/api', field: op, is: Read, also: 1}]", "must be a list of method"),
])
def test_a_mistake_in_what_the_browser_may_do_refuses_the_whole_list(field, why):
    """A field that is written wrong never opens more: nothing is read until it is right."""
    with pytest.raises(CliError, match=why) as e:
        sources.parse(with_field(field))
    assert e.value.code == "VALIDATION_ERROR"


def test_what_the_browser_may_do_is_taken_as_it_is_written():
    more = "session: [sid, auth.t-1], never: [/chat, '#drawer', '.ads', '[data-x]'], find: 'https://www.site.example/s?q={words}', reads: [{method: POST, address: 'https://site.example/api', field: op, is: '[A-Z]+Query'}]"
    e = sources.parse(with_field(more))["site"]
    assert (e.session, e.never, e.find) == (("sid", "auth.t-1"), ("/chat", "#drawer", ".ads", "[data-x]"), "https://www.site.example/s?q={words}")
    assert e.reads == (sources.Read("POST", "https://site.example/api", "op", "[A-Z]+Query"),)


def test_a_list_that_cannot_be_read_opens_nothing(tmp_path):
    with pytest.raises(CliError, match="cannot be read"):
        sources._load(str(tmp_path / "none.yaml"))
    no_page = sources.parse("\n".join(line for line in GOOD.splitlines() if not line.startswith("page")))
    assert set(no_page) == {"site", "feed"}


def test_without_an_entry_for_every_other_host_those_are_refused(monkeypatch):
    monkeypatch.setattr(sources, "entries", lambda: {k: v for k, v in sources.parse(GOOD).items() if k != "page"})
    with pytest.raises(CliError, match="no entry"):
        sources.place(sources.address("https://other.example/"))


def test_the_plain_yaml_reader_agrees():
    text = (config.PACKAGE_ROOT / "config" / "sources.yaml").read_text(encoding="utf-8")
    assert list(yaml.safe_load(text)) == list(sources.entries())
