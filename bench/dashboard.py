"""What the server of `fsh dashboard` adds to the helper process, at full size, on invented data (docs/dashboard.md).

    python bench/dashboard.py --check     exit 1 when a card through the server takes over 10 ms more than through the helper alone

It makes the database of `bench/scale.py` and removes it again; `--dir FOLDER` keeps it there and uses it again. Both ways are asked in turn, so that what else
the computer does counts for both. The helper process and the server are started for this and ended again. Do not run it beside tests or builds.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MOST_MORE_MS, ROUNDS = 10, 60
ROWS = {  # what the page asks, and whether the target counts for it
    "card: many links": ("card", {"id": "1"}, True), "card: usual": ("card", {"id": "77"}, True), "timeline of a card": ("timeline", {"node": "card:77"}, False),
    "a person": ("person", {"id": "person-one"}, False), "search: one word": ("search", {"q": "vostrim"}, False),
}


def serve(ctx: Any) -> None:
    """In a process of its own, as in use. `fsh dashboard` in a terminal of the owner makes the same server; no terminal is imitated here."""
    from fsh.commands import dashboard
    server = dashboard.Dashboard(0, ctx, dashboard.page_files(ROOT / "web" / "dist"))
    print(json.dumps({"port": server.server_address[1], "key": server.key}), flush=True)
    server.serve_forever(0.1)


def measure(ctx: Any, port: int, key: str) -> bool:
    from fsh import daemon
    from fsh.commands.dashboard import command_of
    line = http.client.HTTPConnection("127.0.0.1", port, timeout=60)

    def server(name: str, values: dict[str, str]) -> bytes:
        line.request("GET", f"/api/{name}?{urlencode(values)}", headers={"X-Fsh-Key": key})
        return line.getresponse().read()

    def helper(name: str, values: dict[str, str]) -> bytes:
        reply = daemon.ask(command_of(name, urlencode(values)), ctx)
        if reply is None:
            raise SystemExit("the helper process does not answer: `fsh daemon status` says why")
        return reply.out.encode()

    good = True
    print(f"load average before: {', '.join(f'{x:.1f}' for x in os.getloadavg())} on {os.cpu_count()} processors")
    print(f"\n{'median ms of ' + str(ROUNDS) + ' rounds':28}{'helper':>9}{'server':>9}{'more':>8}{'at most':>9}")
    for row, (name, values, counts) in ROWS.items():
        took: dict[Any, list[float]] = {helper: [], server: []}
        for n in range(ROUNDS + 5):
            said = {}
            for way in (helper, server) if n % 2 else (server, helper):
                began = time.perf_counter()
                said[way] = json.loads(way(name, values))
                took[way].append((time.perf_counter() - began) * 1e3)
            # The helper replaces the invented vectors of the store beside all this, so a search may change between two questions; a real difference stays.
            same = said[helper]["data"] == said[server]["data"] or any(json.loads(helper(name, values))["data"] == json.loads(server(name, values))["data"] for _ in range(5))
            if not said[helper]["ok"] or not same:
                raise SystemExit(f"{row}: the two answers differ, or are none")
        alone, through = (statistics.median(took[way][5:]) for way in (helper, server))
        missed = counts and through - alone > MOST_MORE_MS
        good &= not missed
        print(f"{row:28}{alone:9.1f}{through:9.1f}{through - alone:8.1f}{MOST_MORE_MS if counts else '-':>9}{'  MISSED' if missed else ''}")
    return good


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", type=Path, help="folder for the database, which stays there, as in `bench/scale.py`")
    p.add_argument("--size", choices=["S", "M", "L"], default="L", help="of a database that is still to be made")
    p.add_argument("--check", action="store_true", help="exit 1 when the target is missed")
    p.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    base = Path(os.environ.get("TMPDIR") or Path.home() / ".cache")
    folder = (a.dir or Path(tempfile.mkdtemp(prefix="fsh-", dir=base))).resolve()
    os.environ.update({"HOME": str(folder), "FSH_HOME": str(folder), "FSH_DB": str(folder / "knowledge.db"), "FSH_EMBED_PROVIDER": "hashing", "FSH_NO_DAEMON": "", "FSH_RUN_ID": "", "FSH_UI": ""})
    from fsh import cli, daemon
    ctx = cli.caller([], False)._replace(run_id=None, width=0, caller="person")
    if a.serve:
        serve(ctx)
        return 0
    if not (folder / "knowledge.db").exists():
        subprocess.run([sys.executable, str(ROOT / "bench" / "scale.py"), "--size", a.size, "--dir", str(folder), "--provider", "hashing", "--check", "people"], check=False, stdout=subprocess.DEVNULL)
    server = subprocess.Popen([sys.executable, __file__, "--dir", str(folder), "--serve"], stdout=subprocess.PIPE, text=True)
    try:
        assert server.stdout
        where = json.loads(server.stdout.readline())
        until = time.monotonic() + 60
        while daemon.ask(["stats"], ctx) is None and time.monotonic() < until:  # the first question starts the helper
            time.sleep(0.2)
        good = measure(ctx, where["port"], where["key"])
    finally:
        server.terminate()
        server.wait()
        subprocess.run([sys.executable, "-c", "from fsh.cli import main; main()", "daemon", "stop"], cwd=ROOT, stdout=subprocess.DEVNULL, check=False)
        if not a.dir:
            shutil.rmtree(folder, ignore_errors=True)
    print("the target is met" if good else "the target was MISSED")
    return 0 if good or not a.check else 1


if __name__ == "__main__":
    sys.exit(main())
