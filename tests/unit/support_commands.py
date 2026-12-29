"""The commands that a text names, held against the parsers of fsh: group, verb and options. Nothing is run."""

from __future__ import annotations

import argparse
import re
import sys
from functools import lru_cache
from importlib import import_module

import pytest

from fsh import cli, commands
from fsh.commands import read
from fsh.core.platform import build_parser

OPEN = {"--ui", "--help", "-h", "--db"}  # every command takes these


class _Got(BaseException):
    pass


@lru_cache
def parsers() -> dict[str, argparse.ArgumentParser]:
    """Name of a command -> its parser. The commands of `cli.PASSTHROUGH` make theirs when they are called, so each is called until it wants to read its words."""
    out = {name: commands.parser_of(name, 100) for name in commands.TABLE}
    out["rulebook"] = out.pop("skill")

    def stop(self, *a, **k):
        raise _Got(self)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(argparse.ArgumentParser, "parse_args", stop)
        m.setattr(argparse.ArgumentParser, "parse_known_args", stop)
        m.setattr(sys, "argv", ["fsh", "x"])
        for name, (module, main) in {**cli.PASSTHROUGH, "": ("fsh.cli", "main")}.items():
            if name == "read":
                continue
            try:
                getattr(import_module(module), main)(*([["x"]] if name else []))
            except _Got as e:
                out[name if name not in out else f"{name} (short)"] = e.args[0]
        for source in read.READERS:
            out[f"read {source}"] = build_parser(read.reader(source), source)
    return out


def _subs(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    return next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), {})


def _walk(parser: argparse.ArgumentParser, words: list[str]) -> str | None:
    for i, word in enumerate(words):
        if word.startswith("-") and len(word) > 1:
            for option in word.split("|"):
                option = option.partition("=")[0]
                if option.startswith("--") and option not in OPEN and option not in parser._option_string_actions:
                    return f"{parser.prog} has no {option}"
        elif "|" in word and not _subs(parser):
            return None  # another command begins here
        elif subs := _subs(parser):
            for name in word.split("|"):
                if name in ("X", "…", "...", "") or re.fullmatch(r"[A-Z]+", name):
                    continue
                if name not in subs:
                    return f"{parser.prog} has no {name}"
                if why := _walk(subs[name], words[i + 1:] if "|" not in word else []):
                    return why
            return None
    return None


def refused(command: str) -> str | None:
    """Why fsh would not know this command, or None. `<…>` and "…" stand for anything, `a|b` for each of them, `[…]` for a part that may be left out."""
    text = re.sub(r"\"[^\"]*\"|'[^']*'|<[^<>]*>", "X", command)
    text = re.split(r"\s#|;|&&|\s\|\s|\s>|→|\s—|\s…$", text)[0].replace("\\|", "|")
    words = re.sub(r"[\[\]()]", " ", text).split()[1:]
    if words[:1] == ["kb"]:
        words = words[1:]
        words[:1] = ["rulebook"] if words[:1] == ["skill"] else words[:1]
    if words[:1] == ["skills"]:
        words = ["skill", "list"]
    if not words or re.fullmatch(r"X|…|\.\.\.", words[0]) or words[0].startswith("-"):
        return None
    if words[0] == "tui":
        return None  # a text may say that it is gone
    known = parsers()
    if words[0] == "read":
        if len(words) < 2 or words[1] in ("X", "…") or words[1].startswith("-"):
            return None if len(words) < 3 or words[1].startswith("-") or words[2].startswith("-") else next((f"no reader has {v}" for v in words[2].split("|") if v not in (*read.VERBS, "X", "…")), None)
        return next((f"read has no source {s}" for s in words[1].split("|") if s not in read.READERS), None) or _walk(known[f"read {words[1].split('|')[0]}"], words[2:])
    for name in words[0].split("|"):
        if name == "feedback" and words[1:2] not in (["add"], ["list"], ["handle"]):
            continue  # `fsh feedback card 12 +1`
        if name not in known and name not in _subs(known[""]):
            return f"fsh has no {name}"
    name = words[0]
    if "|" in name or name == "feedback" and words[1:2] not in (["add"], ["list"], ["handle"]):
        return None
    return _walk(known.get(name) or _subs(known[""])[name], words[1:])


def commands_in(text: str) -> list[str]:
    """What stands in a block of commands or between two backticks and begins with `fsh`."""
    blocks = re.findall(r"^```(?:bash|sh|console)?\n(.*?)^```", text, re.S | re.M)
    lines = [line.strip().removeprefix("$ ") for b in blocks for line in re.sub(r"\\\n\s*", " ", b).splitlines()]
    spans = re.findall(r"`([^`\n]+)`", re.sub(r"^```.*?^```", "", text, flags=re.S | re.M))
    out = []
    for c in [*lines, *spans]:
        for part in re.split(r"\s;\s", c):
            if "─" not in part and (m := re.match(r"(?:uv run (?:--project \S+ )?)?(fsh(?: .*)?)$", part.strip())):
                out.append(m[1])
    return out
