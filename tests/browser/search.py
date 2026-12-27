"""The search for the value of a cookie in files, in the names of files and in what the processes of this computer show, in every form it can have there."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from urllib.parse import quote, quote_plus

def forms(value: str) -> dict[str, bytes]:
    """The ways in which a value can stand in a file. Base64 has three, by its place in what was encoded: only the inner part is searched."""
    raw = value.encode()
    out = {"plain": raw, "URL-encoded": quote(value, safe="").encode(), "URL-encoded, small letters": quote(value, safe="").replace("%2F", "%2f").replace("%2B", "%2b").replace("%3D", "%3d").encode(),
           "URL-encoded, slashes kept": quote(value).encode(), "form": quote_plus(value).encode(), "UTF-16 LE": value.encode("utf-16-le"), "UTF-16 BE": value.encode("utf-16-be"), "JSON": json.dumps(value)[1:-1].replace("/", "\\/").encode()}
    for name, text in (("base64", raw), ("base64 of UTF-16", value.encode("utf-16-le"))):
        for shift in range(3):
            coded = base64.b64encode(b"\0" * shift + text)
            inner = coded[(0, 2, 3)[shift]:len(coded) - (4 if coded.endswith(b"=") else 0)]
            out[f"{name}, place {shift}"] = inner
            out[f"{name}, place {shift}, for URLs"] = inner.replace(b"+", b"-").replace(b"/", b"_")
    return out


def places(where: Path, values: dict[str, str], leave_out: Path | None = None) -> list[str]:
    """Every file, name of a file and target of a link below `where` that holds one of the values, in any of their forms."""
    looked_for = [(name, form, coded) for name, value in values.items() for form, coded in forms(value).items()]
    found = []
    for folder, folders, files in os.walk(where):
        if leave_out and Path(folder) == leave_out:
            folders.clear()
            continue
        for name in [*folders, *files]:
            path = Path(folder, name)
            if leave_out and path == leave_out:
                continue
            what = os.fsencode(name) + (b"\0" + os.fsencode(os.readlink(path)) if path.is_symlink() else b"")
            if path.is_file() and not path.is_symlink():
                what += b"\0" + path.read_bytes()
            found += [f"{path}: {value}, {form}" for value, form, coded in looked_for if coded in what]
    return found


def in_processes(values: dict[str, str]) -> list[str]:
    """What other users can read of this computer's processes, and the settings of the processes of this user."""
    looked_for = [(name, form, coded) for name, value in values.items() for form, coded in forms(value).items()]
    found, above, at = [], set(), os.getpid()  # whoever started this test can have named the values on its command line
    while at > 0:
        above.add(str(at))
        at = int(Path("/proc", str(at), "stat").read_text().rpartition(")")[2].split()[1])
    for pid in (n for n in os.listdir("/proc") if n.isdigit() and n not in above):
        for what in ("cmdline", "environ"):
            try:
                text = Path("/proc", pid, what).read_bytes()
            except OSError:
                continue
            found += [f"process {pid}, {what}: {value}, {form}" for value, form, coded in looked_for if coded in text]
    return found
