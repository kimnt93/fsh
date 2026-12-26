"""One of two processes that settle the same questions, or store the same new name, at the same moment.

    python people_worker.py <database> <run> decide <person>     each line is the number of a review: proposes `same` with this person
    python people_worker.py <database> <run> add <employer>      each line is a name: stores a new person with it"""

import json
import sys

from fsh.core import db, persons
from fsh.core.output import CliError

path, run, what, mine = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
conn = db.connect(path)
print("ready", flush=True)
for line in sys.stdin:
    try:
        if what == "decide":
            got = persons.decide(conn, int(line), "same", f"I am for {mine}", "Ada Example", person=mine, ground="detail", run_id=run)
        else:
            got = persons.upsert(conn, {"id": persons.slugify(line.strip()), "canonical_name": line.strip(), "affiliation": mine}, run)
    except CliError as e:
        got = {"refused": e.code}
    print(json.dumps(got), flush=True)
