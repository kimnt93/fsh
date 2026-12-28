#!/usr/bin/env python3
"""Every state of a design in a real browser, driven by agent-browser: a full-page screenshot of each state at each
width of design.json, the accessibility audit, console errors and page errors, the Web Vitals, and with --baseline a
pixel diff against the screenshots of the version before.

    browse_states.py <design-dir> --url http://127.0.0.1:3000 [--out <dir>] [--baseline <dir>] [--only <screen>[/<state>]]
                     [--session <name>]
    browse_states.py --self-test

The design must be running (npm run dev, or npm run build && npm run preview). The browser may reach only the host of
--url, and uses a mouse at every width (the CI screenshots emulate touch at tablet and mobile widths). It writes
<out>/<width>/<screen>/<state>.png (default out: .design/browse in the design), the diff images in <out>/diff/ and
every number in <out>/browse.json, and prints one line per state. --only, once or more, keeps a screen or one state.

Exit 0 = no accessibility violation, console error, page error or layout shift (CLS over 0.1); 1 = some; 2 = usage, or
agent-browser failed. A changed screenshot is reported, never a failure: a new version of a design changes pixels,
and the owner judges them. AGENT_BROWSER names another binary. Standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

TAGS = "wcag2a,wcag2aa,wcag21a,wcag21aa,wcag22a,wcag22aa"
CLS_LIMIT = 0.1


class Failed(Exception):
    """agent-browser could not do a command; the run stops."""


class Browser:
    def __init__(self, binary: str, session: str, host: str, cwd: Path) -> None:
        self.binary, self.session, self.host, self.cwd = binary, session, host, cwd

    def __call__(self, *args: str) -> dict:
        command = [self.binary, "--session", self.session, "--allowed-domains", self.host, "--json", *args]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=180, cwd=self.cwd, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Failed(f"{' '.join(args[:2])}: {error}") from error
        try:
            answer = json.loads(done.stdout)
        except ValueError:
            raise Failed(f"{' '.join(args[:2])}: {(done.stderr or done.stdout).strip()[:300]}") from None
        if not answer.get("success"):
            raise Failed(f"{' '.join(args[:2])}: {answer.get('error')}")
        return answer.get("data") or {}


def session_name(binary: str, cwd: Path) -> str:
    done = subprocess.run([binary, "session", "id", "--scope", "worktree", "--prefix", "design"],
                          capture_output=True, text=True, timeout=60, cwd=cwd, check=False)
    name = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else ""
    if done.returncode != 0 or not name:
        raise Failed(f"session id: {(done.stderr or done.stdout).strip()[:300]}")
    return name


def states(design: dict, only: list[str] | None = None) -> list[tuple[str, str]]:
    every = [(screen, state) for screen, spec in design["screens"].items()
             for state, text in spec["states"].items() if not str(text).strip().startswith("none:")]
    return [(screen, state) for screen, state in every
            if not only or screen in only or f"{screen}/{state}" in only]


def browse(root: Path, url: str, out: Path, baseline: Path | None, browser: Browser,
           only: list[str] | None = None) -> int:
    design = json.loads((root / "design.json").read_text(encoding="utf-8"))
    chosen = states(design, only)
    if not chosen:
        print(f"no state of design.json matches --only {' '.join(only or [])}", file=sys.stderr)
        return 2
    records, failing = [], 0
    try:
        browser("set", "media", "light", "reduced-motion")
        for width, size in design["widths"].items():
            browser("set", "viewport", str(size["width"]), str(size["height"]))
            for screen, state in chosen:
                browser("console", "--clear")
                browser("errors", "--clear")
                browser("open", f"{url.rstrip('/')}/gallery/{screen}/{state}")
                browser("wait", "h1")
                shot = out / width / screen / f"{state}.png"
                shot.parent.mkdir(parents=True, exist_ok=True)
                browser("screenshot", "--full", str(shot))
                audit = browser("a11y", "--tags", TAGS)
                console = [m for m in browser("console").get("messages", []) if m.get("type") == "error"]
                errors = browser("errors").get("errors", [])
                vitals = browser("vitals")
                record = {
                    "width": width, "screen": screen, "state": state, "screenshot": str(shot),
                    "a11y": [{"id": v.get("id"), "impact": v.get("impact"), "help": v.get("help"),
                              "targets": [" ".join(map(str, n.get("target", []))) for n in v.get("nodes", [])][:5]}
                             for v in audit.get("violations", [])],
                    "console": [str(m.get("text", ""))[:300] for m in console],
                    "errors": [str(e.get("text", ""))[:300] for e in errors],
                    "cls": (vitals.get("cls") or {}).get("score"),
                    "lcp_ms": (vitals.get("lcp") or {}).get("startTime"),
                    "diff": None,
                }
                before = baseline / width / screen / f"{state}.png" if baseline else None
                if before is not None and before.is_file():
                    picture = out / "diff" / width / screen / f"{state}.png"
                    picture.parent.mkdir(parents=True, exist_ok=True)
                    diff = browser("diff", "screenshot", "--baseline", str(before), "--full", "--output", str(picture))
                    record["diff"] = {"changed_percent": diff.get("mismatchPercentage") or 0, "image": str(picture),
                                      "size_changed": bool(diff.get("dimensionMismatch"))}
                bad = bool(record["a11y"] or record["console"] or record["errors"]
                           or (record["cls"] or 0) > CLS_LIMIT)
                failing += bad
                records.append(record)
                print(line(record, bad), flush=True)
    finally:
        with contextlib.suppress(Failed):
            browser("close")
    out.mkdir(parents=True, exist_ok=True)
    (out / "browse.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    changed = sum(1 for r in records if r["diff"] and (r["diff"]["size_changed"] or r["diff"]["changed_percent"]))
    compared = f", {changed} changed from the baseline" if baseline else ""
    print(f"{len(records)} state screenshots, {failing} with problems{compared}: {out / 'browse.json'}",
          file=sys.stderr)
    return 1 if failing else 0


def line(record: dict, bad: bool) -> str:
    parts = [f"a11y {len(record['a11y'])}", f"console {len(record['console'])}", f"errors {len(record['errors'])}",
             f"CLS {record['cls'] if record['cls'] is not None else '-'}",
             f"LCP {record['lcp_ms'] if record['lcp_ms'] is not None else '-'} ms"]
    diff = record["diff"]
    if diff:
        parts.append("size changed" if diff["size_changed"] else
                     f"changed {diff['changed_percent']:.2f}%" if diff["changed_percent"] else "unchanged")
    found = [f"{v['id']} ({v['impact']})" for v in record["a11y"]] + record["console"] + record["errors"]
    tail = f"  <- {'; '.join(found)[:200]}" if found else ""
    return f"{'FAIL' if bad else 'ok  '} {record['width']:<8} {record['screen']} {record['state']}: " \
           f"{', '.join(parts)}{tail}"


# ---------------------------------------------------------------------------------------------------- self-test

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
assert args[0] == "--session" and args[2] == "--allowed-domains" and args[4] == "--json", args
command, rest = args[5], args[6:]
state = open(os.environ["FAKE_STATE"]).read() if os.path.exists(os.environ["FAKE_STATE"]) else ""
data = {}
if command == "open":
    if "/broken/" in rest[0]:
        print(json.dumps({"success": False, "data": None, "error": "net::ERR_CONNECTION_REFUSED"})); sys.exit(1)
    open(os.environ["FAKE_STATE"], "w").write(rest[0])
elif command == "screenshot":
    open(rest[-1], "wb").write(b"png")
elif command == "a11y":
    if state.endswith("/list/error"):
        data = {"violations": [{"id": "color-contrast", "impact": "serious", "help": "contrast",
                                "nodes": [{"target": [".notice"]}]}]}
    else:
        data = {"violations": []}
elif command == "console":
    data = {"messages": [{"type": "warning", "text": "slow"}]}
elif command == "errors":
    data = {"errors": []}
elif command == "vitals":
    data = {"cls": {"score": 0.0}, "lcp": {"startTime": 120}}
elif command == "diff":
    open(rest[rest.index("--output") + 1], "wb").write(b"png")
    data = {"mismatchPercentage": 2.5, "dimensionMismatch": None}
print(json.dumps({"success": True, "data": data, "error": None}))
'''


def self_test() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root, home = Path(tmp) / "design", Path(tmp)
        root.mkdir()
        (root / "design.json").write_text(json.dumps({
            "widths": {"desktop": {"width": 1440, "height": 900}, "mobile": {"width": 360, "height": 800}},
            "screens": {"list": {"title": "Items", "states": {
                "ready": "rows", "error": "a retry", "empty": "none: the list always has rows by contract"}}},
        }), encoding="utf-8")
        fake = home / "agent-browser"
        fake.write_text(FAKE, encoding="utf-8")
        fake.chmod(0o755)
        log = home / "log.jsonl"
        os.environ["FAKE_LOG"], os.environ["FAKE_STATE"] = str(log), str(home / "state")
        baseline = home / "before"
        (baseline / "mobile" / "list").mkdir(parents=True)
        (baseline / "mobile" / "list" / "ready.png").write_bytes(b"png")
        out = home / "out"
        browser = Browser(str(fake), "design-test", "127.0.0.1", root)
        with contextlib.redirect_stdout(io.StringIO()) as printed, contextlib.redirect_stderr(io.StringIO()) as told:
            code = browse(root, "http://127.0.0.1:3000/", out, baseline, browser)
        assert code == 1, (code, printed.getvalue())
        assert "4 state screenshots, 2 with problems, 1 changed from the baseline" in told.getvalue(), told.getvalue()
        assert "mobile   list ready: a11y 0, console 0, errors 0, CLS 0.0, LCP 120 ms, changed 2.50%" in printed.getvalue()
        calls = [json.loads(text)[5:] for text in log.read_text().splitlines()]
        opened = [c[1] for c in calls if c[0] == "open"]
        assert opened == ["http://127.0.0.1:3000/gallery/list/ready", "http://127.0.0.1:3000/gallery/list/error"] * 2
        assert calls[0] == ["set", "media", "light", "reduced-motion"] and calls[-1] == ["close"], calls
        assert calls[1] == ["set", "viewport", "1440", "900"], calls[1]
        first_open = calls.index(["open", opened[0]])
        assert calls[first_open - 2:first_open] == [["console", "--clear"], ["errors", "--clear"]], calls
        assert sum(1 for c in calls if c[0] == "diff") == 1, "only a state with a baseline is compared"
        assert all((out / w / "list" / f"{s}.png").is_file() for w in ("desktop", "mobile") for s in ("ready", "error"))
        records = json.loads((out / "browse.json").read_text())
        assert len(records) == 4 and records[0]["console"] == [] and records[0]["lcp_ms"] == 120, records[0]
        failing = [(r["width"], r["state"]) for r in records if r["a11y"]]
        assert failing == [("desktop", "error"), ("mobile", "error")], failing
        assert next(r for r in records if r["diff"])["diff"]["changed_percent"] == 2.5
        assert "FAIL desktop  list error" in printed.getvalue() and "color-contrast (serious)" in printed.getvalue()

        log.write_text("")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert browse(root, "http://127.0.0.1:3000", home / "one", None, browser, ["list/ready"]) == 0
            opened = [json.loads(text)[6] for text in log.read_text().splitlines() if json.loads(text)[5] == "open"]
            assert opened == ["http://127.0.0.1:3000/gallery/list/ready"] * 2, opened
            log.write_text("")
            assert browse(root, "http://127.0.0.1:3000", home / "none", None, browser, ["list/empty"]) == 2
            assert log.read_text() == "", "a filter that matches nothing starts no browser"
            try:
                browse(root, "http://127.0.0.1:3000/broken/", home / "out2", None,
                       Browser(str(fake), "design-test", "127.0.0.1", root))
            except Failed as error:
                assert "ERR_CONNECTION_REFUSED" in str(error)
            else:
                raise AssertionError("a failed open must stop the run")
        assert json.loads(log.read_text().splitlines()[-1])[5:] == ["close"], "the browser is closed after a failure"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert main([str(root)]) == 2, "--url is required"
    print("self-test passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("design", nargs="?", help="the design app's directory (holds design.json)")
    parser.add_argument("--url", help="where the design runs, such as http://127.0.0.1:3000")
    parser.add_argument("--out", help="where the screenshots go (default: <design>/.design/browse)")
    parser.add_argument("--baseline", help="the screenshots of the version before, to diff against")
    parser.add_argument("--only", action="append", metavar="SCREEN[/STATE]",
                        help="browse only this screen or state; give it more than once for more")
    parser.add_argument("--session", help="the agent-browser session (default: one for this worktree)")
    parser.add_argument("--self-test", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    if args.self_test:
        return self_test()
    if not args.design or not args.url or not (Path(args.design) / "design.json").is_file():
        print("usage: browse_states.py <design-dir> --url <http://host:port> [--out d] [--baseline d] "
              "[--only screen[/state]] [--session s]", file=sys.stderr)
        return 2
    root = Path(args.design).resolve()
    host = urlsplit(args.url).hostname
    if not host:
        print(f"not a URL: {args.url}", file=sys.stderr)
        return 2
    binary = os.environ.get("AGENT_BROWSER", "agent-browser")
    try:
        session = args.session or session_name(binary, root)
        out = Path(args.out).resolve() if args.out else root / ".design" / "browse"
        baseline = Path(args.baseline).resolve() if args.baseline else None
        return browse(root, args.url, out, baseline, Browser(binary, session, host, root), args.only)
    except Failed as error:
        print(f"agent-browser failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
