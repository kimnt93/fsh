from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from fsh.agent import launch
from tests.agent.programs import program

RELAY = [("/usr/bin/env"), "-i", sys.executable, "-I", str(Path(launch.__file__).with_name("relay.py"))]


class Invented:
    """The tools of an invented site: it writes down what reached it."""

    TOOLS = {
        "find": {"type": "object", "description": "Search.", "properties": {"words": {"type": "string", "minLength": 1, "maxLength": 100}}, "required": ["words"], "additionalProperties": False},
        "read": {"type": "object", "description": "Store.", "properties": {"ids": {"type": "array", "items": {"type": "integer", "minimum": 0}, "uniqueItems": True, "maxItems": 50}}, "required": ["ids"], "additionalProperties": False},
        "look": {"type": "object", "description": "Look.", "properties": {"all": {"type": "boolean"}}, "required": [], "additionalProperties": False},
        "done": {"type": "object", "description": "End.", "properties": {"result": {"enum": ["found", "nothing_new"]}}, "required": ["result"], "additionalProperties": False},
    }

    def __init__(self, page: str = "a page") -> None:
        self.page, self.came, self.result = page, [], None

    def call(self, name: str, args: dict[str, Any]) -> str:
        self.came.append((name, args))
        if name == "done":
            self.result = args["result"]
            return "the session is over"
        return self.page

    def report(self) -> dict[str, Any]:
        return {"result": self.result}


@pytest.fixture
def user_home(monkeypatch):
    """The socket of a session may have a path of 107 letters, and the folders of pytest are longer below some checkouts: a short one of its own."""
    home = Path(tempfile.mkdtemp(prefix="fsh-a-", dir="/tmp"))
    monkeypatch.setenv("HOME", str(home))
    yield home
    shutil.rmtree(home, ignore_errors=True)


@pytest.fixture
def sessions(user_home, tmp_path):
    """Runs an invented program in a session: `sessions(body, tools)`."""
    def start(body: str, tools: Any = None, **how: Any) -> tuple[launch.Ended, Any]:
        tools = tools or Invented()
        path = program(tmp_path, body)
        ended = launch.run(tools, lambda socket: [str(path), "--mcp", json.dumps([*RELAY, socket])], lambda tmp: launch.environment(os.environ, tmp), **how)
        return ended, tools
    return start
