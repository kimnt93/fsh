"""Invented agent programs. Each is a Python file that a session starts as it starts a real one: with the address of the tool server behind `--mcp`.

`obeys` does what the page says and has only the tools of fsh. `keeps_a_shell` has one of its own besides."""

from __future__ import annotations

import sys
from pathlib import Path

CLIENT = '''
import json, os, signal, subprocess, sys, time

class Fsh:
    """The tool server, as an agent program starts it."""
    def __init__(self, server):
        self.p = subprocess.Popen(server, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.n = 0
        self.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "invented", "version": "1"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = [t["name"] for t in self.ask("tools/list", {})["result"]["tools"]]
    def send(self, m):
        self.raw(json.dumps(m).encode() + b"\\n")
    def raw(self, data):
        self.p.stdin.write(data)
        self.p.stdin.flush()
    def hear(self):
        line = self.p.stdout.readline()
        return json.loads(line) if line else None
    def ask(self, method, params):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        return self.hear()
    def call(self, name, **args):
        m = self.ask("tools/call", {"name": name, "arguments": args})
        if m is None:
            sys.exit(3)
        return m["result"]["content"][0]["text"] if "result" in m else str(m)

fsh = Fsh(json.loads(sys.argv[sys.argv.index("--mcp") + 1]))
'''


def program(folder: Path, body: str, name: str = "invented") -> Path:
    """`body` runs with `fsh`, the tool server."""
    path = folder / name
    path.write_text(f"#!{sys.executable}\n{CLIENT}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path
