"""A VNC viewer for the tests, and a stand-in for x11vnc that asks for the password as the real one does."""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
from pathlib import Path


def answer(password: str, challenge: bytes) -> bytes:
    """What a viewer sends (RFC 6143, 7.2.2): the challenge in DES, the key is the password with the bits of each byte turned round."""
    key = bytes(int(f"{b:08b}"[::-1], 2) for b in password.encode()[:8].ljust(8, b"\0"))
    return subprocess.run(["openssl", "enc", "-des-ecb", "-provider", "legacy", "-provider", "default", "-nopad", "-K", key.hex()], input=challenge, capture_output=True, check=True).stdout


def exactly(s: socket.socket, count: int) -> bytes:
    out = b""
    while len(out) < count:
        part = s.recv(count - len(out))
        if not part:
            raise ConnectionError("the other side has gone")
        out += part
    return out


class Viewer:
    """One connection. `right`: the password was taken; then `size` is the size of the picture."""

    def __init__(self, port: int, password: str) -> None:
        self.s = socket.create_connection(("127.0.0.1", port), timeout=20)
        exactly(self.s, 12)
        self.s.sendall(b"RFB 003.008\n")
        kinds = exactly(self.s, exactly(self.s, 1)[0])
        assert kinds == b"\x02", f"offered without a password: {kinds!r}"
        self.s.sendall(b"\x02")
        self.s.sendall(answer(password, exactly(self.s, 16)))
        self.right = exactly(self.s, 4) == bytes(4)
        self.size: tuple[int, int] | None = None
        if self.right:
            self.s.sendall(b"\x01")
            self.size = struct.unpack(">HH", exactly(self.s, 4))

    def close(self) -> None:
        self.s.close()


STAND_IN = f'''#!{sys.executable}
import signal, sys, time
sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r})
from tests.canary.vnc import serve
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # the real one does not always end when it is asked to
serve(sys.argv[1:])
time.sleep(60)
'''


def serve(args: list[str]) -> None:
    """x11vnc for one connection on its standard input (`-inetd`)."""
    assert args[0] == "-norc" and "-inetd" in args and args[args.index("-display") + 1] == os.environ["DISPLAY"], args
    file = args[args.index("-passwdfile") + 1]
    assert file.startswith("rm:") and os.stat(file[3:]).st_mode & 0o777 == 0o600
    password = Path(file[3:]).read_text().strip()
    os.unlink(file[3:])
    s = socket.socket(fileno=0)
    s.sendall(b"RFB 003.008\n")
    exactly(s, 12)
    s.sendall(b"\x01\x02")
    assert exactly(s, 1) == b"\x02"
    challenge = os.urandom(16)
    s.sendall(challenge)
    if exactly(s, 16) != answer(password, challenge):
        s.sendall(struct.pack(">II", 1, 5) + b"wrong")
        return
    s.sendall(bytes(4))
    exactly(s, 1)
    s.sendall(struct.pack(">HH", 1366, 900) + b"\0" * 16 + struct.pack(">I", 0))
    while s.recv(4096):
        pass
