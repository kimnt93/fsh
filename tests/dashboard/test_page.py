"""The built page that is committed: what fsh installs and serves."""

from __future__ import annotations

import re
from pathlib import Path

from fsh.agent import launch
from fsh.commands import dashboard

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
