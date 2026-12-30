"""The built page that is committed: what fsh installs and serves."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from fsh.agent import launch
from fsh.commands import dashboard
from fsh.core import persons, user_cli
from fsh.core.output import CliError

WEB = Path(__file__).resolve().parents[2] / "web"
FILES = dashboard.page_files(WEB / "dist")


def test_nothing_in_the_page_needs_an_exception_of_the_policy():
    html = FILES["/index.html"].body.decode()
    assert re.findall(r"<script(?![^>]* src=\"/)|<style| style=| on\w+=|data:|https?:", html) == []
    assert all(b"url(data:" not in f.body for name, f in FILES.items() if name.endswith(".css"))
    assert not [name for name, f in FILES.items() if f.type == "application/octet-stream"], "a file without a type is not drawn with `nosniff`"


def test_the_page_names_no_folder_of_a_computer_and_no_source_map():
    for name, f in FILES.items():
        assert not name.endswith(".map") and b"sourceMappingURL" not in f.body, name
        assert re.findall(rb"/(?:home|Users|root|work|tmp)/[\w.-]+", f.body) == [], name


def test_the_licence_of_each_part_goes_along():
    told = FILES["/licenses.txt"].body.decode()
    for part in ("react", "react-dom", "scheduler", "Source Sans 3", "Source Serif 4", "Source Code Pro"):
        assert re.search(re.escape(part).replace(r"\ ", "[ -]"), told, re.I), part
    assert "SIL OPEN FONT LICENSE" in told and "Permission is hereby granted, free of charge" in told


def test_the_limit_of_a_locked_session_is_the_one_that_the_page_shows():
    said = re.search(r"CALLS = (\d+)", (WEB / "src/screens/sources/state.ts").read_text(encoding="utf-8"))
    assert said and int(said[1]) == launch.CALLS


def test_the_command_reads_each_list_as_the_page_writes_it_and_refuses_what_the_page_never_writes():
    """The page is tried against the same file in web/live/commands.test.ts, and both against each other on any list in `make -C web live`."""
    examples = json.loads((WEB / "live/answers.examples.json").read_text(encoding="utf-8"))
    assert len(examples["lists"]) > 5 and len(examples["refused"]) > 5
    for one in examples["lists"]:
        assert [(a.review_id, a.mark, a.answer, a.person, a.seconds) for a in user_cli.answers_of(one["text"])] == [(a["id"], a["mark"], a["as"], a["person"], a["seconds"]) for a in one["answers"]]
    for a in examples["refused"]:
        said = f"{a['id']}.{a['mark']}={a['as']}" + (f":{a['person'] or ''}" if a["as"] in ("same", "not-same") else "") + ("" if a["seconds"] is None else f"/{a['seconds']}")
        with pytest.raises(CliError) as e:
            user_cli.answers_of(said)
        assert e.value.code == "VALIDATION_ERROR", said


def test_the_command_reads_each_list_of_judged_cards_as_the_page_writes_it():
    examples = json.loads((WEB / "live/answers.examples.json").read_text(encoding="utf-8"))
    assert len(examples["cards"]) > 3 and len(examples["refused_cards"]) > 5
    for one in examples["cards"]:
        assert [a._asdict() for a in user_cli.cards_of(one["text"])] == [{"number": a["id"], "mark": a["mark"], "answer": a["as"], "cause": a["cause"], "seconds": a["seconds"]} for a in one["answers"]]
    for a in examples["refused_cards"]:
        said = f"{a['id']}.{a['mark']}={a['as']}" + (f":{a['cause'] or ''}" if a["as"] == "wrong" or a["cause"] else "") + ("" if a["seconds"] is None else f"/{a['seconds']}")
        with pytest.raises(CliError) as e:
            user_cli.cards_of(said)
        assert e.value.code == "VALIDATION_ERROR", said


def test_the_most_answers_and_seconds_are_the_same_on_both_sides():
    said = (WEB / "src/screens/review/commands.ts").read_text(encoding="utf-8")
    seconds = re.search(r"MOST_SECONDS = (\d+)", said)
    most = re.search(r"MOST_ANSWERS = (\d+)", said)
    assert most and int(most[1]) == user_cli.MOST_ANSWERS
    assert seconds and int(seconds[1]) == persons.MOST_SECONDS
