"""One of two processes that want the same thing at the same moment. The test starts it, sends a line for each round, and reads what it got.

    python two_at_once.py <what> <seconds to add to the clock> <number> [<number>]"""

import json
import sys
import time

from fsh.core import http, sites, sources

what, shift, number, *more = sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), *map(int, sys.argv[4:])
sources.clock = sites.clock = lambda: time.time() + shift
print("ready", flush=True)
for round_, _line in enumerate(sys.stdin):
    got = []
    if what == "gap":  # five requests, each waits for its turn
        for _ in range(5):
            http.turn(sources.Place(f"round{round_}", sources.Fast(number, 1000)))
            got.append(sources.clock())
    elif what == "day":  # as many as there are
        while (wait := sources.reserve(sources.Place(f"round{round_}", sources.Fast(1, number)))) is None or not wait.full:
            got += [sources.clock()] if wait is None else []
    else:
        sites.GAP, limit, sites.with_user = number, more[0], lambda db: False
        site = sites.Site(f"round{round_}", ("invented.localhost",), limit, own=False)
        with sites.opened() as db:
            while len(got) < 5:
                answer = sites.take_step(db, site, 7, "scroll", sites.clock())
                if isinstance(answer, sites.Step):
                    got.append(sites.clock())
                elif answer.code != sites.WAIT:
                    break
                else:
                    time.sleep(answer.wait_ms / 1000)
            sites.close_page(db, site, 7)  # the page of the next round is another one
    print(json.dumps(got), flush=True)
