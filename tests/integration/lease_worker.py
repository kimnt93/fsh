"""A worker in a process of its own. It takes its times as arguments, so that no test waits for 30 minutes.

    python lease_worker.py <database> <run> next              each line of standard input is a time: takes items one by one until none is left
    python lease_worker.py <database> <run> claim             each line is `<time> <content> …`: claims them one by one
    python lease_worker.py <database> <run> take <time>       takes what there is, says so, and works for ever
    python lease_worker.py <database> <run> commit <time> <file>    holds `youtube:abc123def45` and commits decisions, but stops before the commit
    python lease_worker.py <database> <run> done <time> <last>      the same with `content done`"""

import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from fsh.core import cards, content, db, queue, runs
from fsh.core.output import CliError

path, run, what, *more = sys.argv[1], int(sys.argv[2]), sys.argv[3], *sys.argv[4:]
conn = db.connect(path)


def say(got: object) -> None:
    print(json.dumps(got), flush=True)


def claim(content_id: str, now: str) -> int | None:
    time.sleep(0.002)  # as if it worked: the other one gets its turn
    try:
        return content.claim_content(conn, content_id, run, now=now)["lease"]
    except CliError:
        return None


@contextmanager
def never_commits(c):
    """Everything is written, and the process is ended before the `COMMIT`."""
    c.execute("BEGIN IMMEDIATE")
    yield c
    say("in the middle")
    time.sleep(600)


if what in ("next", "claim"):
    say("ready")
    for line in sys.stdin:
        now, *ids = line.split()
        if what == "next":
            got = []
            while items := queue.next_items(conn, 1, None, run, now):
                got += [[i["id"], i["lease"]] for i in items]
                time.sleep(0.002)  # as if it worked: the other one gets its turn
        else:
            got = [[i, lease] for i in ids if (lease := claim(i, now))]
        say(got)
elif what == "take":
    say([[i["id"], i["lease"]] for i in queue.next_items(conn, 5, None, run, more[0])] + [[r["id"], claim(r["id"], more[0])] for r in content.list_contents(conn, "new")])
    time.sleep(600)
else:
    claim("youtube:abc123def45", more[0])
    runs.utc_now = lambda: more[0]
    if what == "commit":
        cards.transaction = never_commits
        cards.commit_decisions(conn, json.loads(Path(more[1]).read_text(encoding="utf-8")), run)
    else:
        content.transaction = never_commits
        content.set_done(conn, "youtube:abc123def45", int(more[1]), 1, None, run, now=more[0])
