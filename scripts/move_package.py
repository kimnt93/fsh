#!/usr/bin/env python3
"""Move the package `finsocnet/` to `fsh/` and rename it in every text file that git knows.

    python3 scripts/move_package.py            # do it; run `uv lock` afterwards, then commit
    python3 scripts/move_package.py --check    # change nothing; exit 1 when an old name is left

A second run changes nothing. A branch that edited files at the old paths first runs
`git -c merge.directoryRenames=true rebase origin/main` (the setting takes new files along to `fsh/`), then this script, and commits.
The other way round works, too, but conflicts in every renamed line that `main` changed again. The whole change is worked out
first: when a file exists at both places with different text, nothing is touched and the files are listed. Standard library only.

Stays as it is: history (`legacy/`, recorded results, old decision records), migrations except their imports, values stored in a database, the slash commands
`/finsocnet:…`, the folders in the user's home, and `FINSOCNET_HOME` and `FINSOCNET_ROOT`, which name the checkout."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

OLD, NEW = "finsocnet", "fsh"
HISTORY = ("legacy/", "evals/", "specs/improvements/", "docs/goals/", "docs/assets/", "tests/fixtures/")
LIVING = ("evals/README.md",)
SKIP = {"uv.lock", "web/package-lock.json", "CHANGELOG.md", "scripts/move_package.py", "tests/unit/test_move_package.py"}
RECORDS = ("specs/README.md", "## 3. Architecture Decision Records", "\n## 4")  # file, first and last heading of a part that stays

MODULES = "core|adapters|cli|installer|skills|tui"
COMMANDS = "kb|eval|session|explore|persons|feedback|search|serve|tui|stats|skills|strategy|install"
SETTINGS = "RUN_ID|LOG_LEVEL|UI_COLOR|UI|EMBED_PROVIDER|EMBED_MODEL|PROXY|ALLOW_NPX|REA_VERSION|REA_TIMEOUT|EXPORT_CHROME_FLAGS|INSTALL_HOME|SERVE_URL|SERVE"
FREE = r"(?<![\w/~.:-])"  # not part of a longer name, a path in the user's home or a slash command

IMPORT = re.compile(r"(?<=^from )finsocnet\.", re.M)
RULES = [(re.compile(a, re.M), b) for a, b in [
    (r"\brecursive-alpha/finsocnet\b", "kimnt93/fsh"),  # where the repository was on the day of this move; today it is lazyquant-org/fsh
    (rf"(?<![\w/~.-])finsocnet\.({MODULES})\b", r"fsh.\1"),
    (r"^(\s*from )finsocnet( import )", r"\1fsh\2"),
    (r'getLogger\("finsocnet\b', 'getLogger("fsh'),
    (rf"(?<![\w/~.-])((?:\./)?)finsocnet/(?=(?:{MODULES})(?:/|\.py\b)|(?:__init__\.py|__pycache__)|[^\w.\-…]|$)", r"\1fsh/"),
    (r'"finsocnet" / "core"', '"fsh" / "core"'),
    (rf"{FREE}finsocnet(?=[ \t]+(?:{COMMANDS})\b)", "fsh"),
    (r"\buv run finsocnet\b(?!-)", "uv run fsh"),
    (r'"run", "finsocnet"', '"run", "fsh"'),
    (r"`finsocnet`(?= (?:CLI|commands?)\b)|\bfinsocnet(?= CLI\b)", lambda m: m.group().replace(OLD, NEW)),
    (r"\b([Aa]) FinSocNet\b", r"\1n fsh"),
    (r"\bFinSocNet\b", "fsh"),
    (r"\bFINSOCNET KNOWLEDGE BASE\b", "FSH KNOWLEDGE BASE"),
]]
PY_SETTING = re.compile(rf'\bos\.(?:getenv|environ\.get)\("FINSOCNET_({SETTINGS})"')
NAMED_SETTING = re.compile(rf"\bFINSOCNET_({SETTINGS})\b")
PYPROJECT = [(re.compile(a, re.M), b) for a, b in [
    (r'^name = "finsocnet"$', 'name = "fsh"'),
    (r'^packages = \["finsocnet"\]$', 'packages = ["fsh"]'),
    (r'(?<!^fsh = "fsh\.cli:main"\n)^finsocnet = "fsh\.cli:main"$', 'fsh = "fsh.cli:main"\nfinsocnet = "fsh.cli:main"'),
]]


def new_path(rel: str) -> str:
    return NEW + rel[len(OLD):] if rel.startswith(OLD + "/") else rel


def stays(rel: str) -> bool:
    return rel in SKIP or (rel.startswith(HISTORY) and rel not in LIVING)


def rewrite(rel: str, text: str) -> str:
    """The text of the file `rel` with the new names. Rewriting the result again gives the same result."""
    if stays(rel):
        return text
    if rel == RECORDS[0] and RECORDS[1] in text:
        start = text.index(RECORDS[1])
        end = text.find(RECORDS[2], start)
        end = len(text) if end < 0 else end
        return _apply(rel, text[:start]) + text[start:end] + _apply(rel, text[end:])
    return _apply(rel, text)


def _apply(rel: str, text: str) -> str:
    if rel.startswith("migrations/"):  # released: only what one needs to run
        return IMPORT.sub("fsh.", text) if rel.endswith(".py") else text
    for pattern, new in RULES:
        text = pattern.sub(new, text)
    if rel.endswith(".py"):
        text = PY_SETTING.sub(r'config.setting("\1"', text)
    if rel.endswith((".py", ".md")):
        text = NAMED_SETTING.sub(r"FSH_\1", text)
    if rel == "pyproject.toml":
        for pattern, new in PYPROJECT:
            text = pattern.sub(new, text)
    return text


def git_files(root: Path) -> list[str]:
    """Tracked files and new files that git does not ignore."""
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"], check=True, capture_output=True).stdout
    return sorted({os.fsdecode(f) for f in out.split(b"\0") if f})


def plan(root: Path) -> tuple[dict[str, tuple[str, bytes]], list[str]]:
    """({file: (its new path, its new bytes)}, [files that exist at both places and differ]); reads only."""
    changes: dict[str, tuple[str, bytes]] = {}
    clashes: list[str] = []
    for rel in git_files(root):
        src = root / rel
        if src.is_symlink() or not src.is_file():
            continue
        raw = src.read_bytes()
        try:
            new = raw if b"\0" in raw else rewrite(rel, raw.decode("utf-8")).encode("utf-8")
        except UnicodeDecodeError:
            new = raw
        target = new_path(rel)
        if target != rel and (root / target).exists():
            there = (root / target).read_bytes()
            try:
                there = rewrite(target, there.decode("utf-8")).encode("utf-8")
            except UnicodeDecodeError:
                pass
            if there != new:
                clashes.append(f"{rel} and {target}")
        if target != rel or new != raw:
            changes[rel] = (target, new)
    return changes, clashes


def apply(root: Path, changes: dict[str, tuple[str, bytes]]) -> None:
    for rel, (target, new) in changes.items():
        src, dst = root / rel, root / target
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst == src:
            src.write_bytes(new)
            continue
        tmp = dst.with_name(dst.name + ".moving")  # a stop in between leaves the old file; the next run finishes
        tmp.write_bytes(new)
        shutil.copymode(src, tmp)
        os.replace(tmp, dst)
        src.unlink()
    old = root / OLD
    if old.is_dir():
        for d in sorted((p for p in old.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
            if d.name == "__pycache__":
                shutil.rmtree(d)
            elif not any(d.iterdir()):
                d.rmdir()
        if not any(old.iterdir()):
            old.rmdir()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="the checkout (default: the one of this script)")
    p.add_argument("--check", action="store_true", help="change nothing; exit 1 when something would change")
    a = p.parse_args(argv)
    changes, clashes = plan(a.root)
    if clashes:
        print("These files exist at both places with different text. Keep one of each pair, then run this again:", *clashes, sep="\n  ", file=sys.stderr)
        return 2
    moved = sum(rel != target for rel, (target, _) in changes.items())
    if a.check:
        print(*(f"{rel} -> {target}" if rel != target else rel for rel, (target, _) in changes.items()), sep="\n", end="\n" if changes else "")
        print(f"{len(changes)} file(s) would change" if changes else "nothing to do")
        return 1 if changes else 0
    apply(a.root, changes)
    print(f"{moved} file(s) moved, {len(changes) - moved} changed in place." + (" Now run `uv lock` and commit." if changes else " Nothing to do."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
