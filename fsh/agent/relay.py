"""The tool server that an agent program starts: it passes lines between the program and the socket of fsh, and does nothing else.

It runs as `python -I relay.py <socket>` without a single variable of the caller, needs nothing of fsh and understands nothing of what passes."""

from __future__ import annotations

import os
import select
import socket
import sys


def main(path: str) -> None:
    there = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    there.connect(path)
    ways = {0: there.fileno(), there.fileno(): 1}
    while True:
        for source in select.select(list(ways), [], [])[0]:
            data = os.read(source, 65536)
            if not data:
                return  # either side has ended: the other one hears it
            while data:
                data = data[os.write(ways[source], data):]


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except OSError:  # fsh has ended the session
        sys.exit(1)
