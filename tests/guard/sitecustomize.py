"""No test leaves this machine. Python runs this file at every start of a process that has this folder in PYTHONPATH (`tests/conftest.py`), so it
also watches the commands that a test starts. A connection or a name look-up that would leave fails, and is written down so that the test fails too."""

import ipaddress
import os
import sys

LOG = os.environ.get("FSH_TEST_GUARD", "")  # where it writes; one hook per process, however often this file runs


def local(host):
    if host in (None, "", "localhost", b"localhost", "0.0.0.0", "::"):
        return True
    text = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host)
    try:
        return ipaddress.ip_address(text.partition("%")[0]).is_loopback
    except ValueError:
        return text.endswith(".localhost")


def _numeric(host):
    try:
        ipaddress.ip_address(host.decode() if isinstance(host, bytes) else str(host))
        return True
    except ValueError:
        return False


def watch(event, args):
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if not isinstance(address, tuple) or local(address[0]):
            return
        host = address[0]
    elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
        host = args[0]
        if local(host) or _numeric(host):  # a number asks nobody
            return
    else:
        return
    with open(sys.fsh_test_guard, "a", encoding="utf-8") as f:
        f.write(f"{event} {host!r} from {' '.join(sys.argv[:3])}\n")
    raise PermissionError(f"a test may not leave this machine: {event} {host!r}")


if LOG:
    if not hasattr(sys, "fsh_test_guard"):
        sys.addaudithook(watch)
    sys.fsh_test_guard = LOG
