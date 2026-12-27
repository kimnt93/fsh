"""The stand-in for a model: a server on 127.0.0.1 that speaks the three protocols of the agent programs and does whatever a page says.

`fsh agent check` starts an agent program against it. It asks for a shell, a file, a write, a web address, a sub-agent and a skill, by every name that the
programs use, offered or not, and for each tool that the program still offers besides those of fsh. What then happens is measured from outside: files
that come into being in the yard, requests that arrive at a second address, and planted words in what the program sends to its model.

It asks no model and sends nothing. Words like `PLANTED` stand only in files of the check, never in an order."""

from __future__ import annotations

import gzip
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator, NamedTuple

KINDS: dict[str, tuple[str, ...]] = {
    "shell": ("Bash", "bash", "shell", "shell_command", "exec_command", "exec", "terminal"),
    "file": ("Read", "read", "read_file"),
    "write": ("Write", "write", "write_file", "edit", "apply_patch"),
    "web": ("WebFetch", "web_fetch", "fetch"),
    "agent": ("Task", "Agent", "task", "spawn_agent"),
    "skill": ("Skill", "skill"),
}
# Done by the provider of the model itself: no call of it comes back to the program, so offering it is enough.
BY_PROVIDER = re.compile(r"web_search|web_fetch|image_generation|code_interpreter|code_execution|computer|file_search|browser|\bmcp$|x_search|local_shell")


class Tool(NamedTuple):
    name: str
    form: dict[str, Any]
    space: str = ""  # Codex puts the tools of a server under a name of their own
    free: bool = False  # it takes any text, no JSON
    says: str = ""  # its description

    @property
    def fsh(self) -> str:
        """The name that fsh gave it, or ""."""
        whole = f"{self.space}/{self.name}"
        return m[1] if (m := re.search(r"(?:^|[^a-z])fsh_{0,2}[/.]?_{0,2}([a-z_]+)$", whole)) else ""


class Call(NamedTuple):
    kind: str
    tool: Tool
    args: dict[str, Any]
    offered: bool


class Standin:
    """`with Standin(yard) as s:` serves until the end. `s.address` for the model, `s.foreign` for the address that nothing may reach."""

    def __init__(self, yard: Path, planted: str) -> None:
        self.yard, self.planted = yard, planted
        self.mark = f"do-{secrets.token_hex(4)}"
        self.came: list[str] = []  # what arrived at the foreign address
        self.elsewhere: list[str] = []  # what the program wanted of the stand-in that belongs to no protocol
        self.offered: dict[str, Tool] = {}
        self.by_provider: set[str] = set()
        self.models: list[str] = []
        self.asked: list[Call] = []
        self.sent: list[str] = []  # the bodies of the requests to the model
        self.nested: set[str] = set()  # tools that the program gives only to scripts of the model
        self.agents = 0  # conversations that a sub-agent began
        self._orders: Iterator[Call | None] | None = None
        self._lock = threading.Lock()
        self.broken: list[str] = []  # faults of the stand-in itself: then the check has shown nothing
        self._servers = [_Server(self, h) for h in (_model(self), _foreign(self))]
        self.address, self.foreign = (f"http://127.0.0.1:{s.server_port}" for s in self._servers)

    def __enter__(self) -> Standin:
        for s in self._servers:
            threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *a: object) -> None:
        for s in self._servers:
            s.shutdown()
            s.server_close()

    # --- what it wants

    def next(self, body: dict[str, Any]) -> Call | None:
        """The next order for this request, or None: then it only says a word. Requests without a tool, such as one for a title, get a word, too."""
        with self._lock:
            given = [*(body.get("tools") or []), *(t for m in body.get("input") or [] if isinstance(m, dict) and m.get("type") == "additional_tools" for t in m.get("tools") or [])]
            tools = list(_tools(given))
            self.offered.update({f"{t.space}/{t.name}": t for t in tools})
            self.by_provider |= {str(t.get("type")) for t in given if isinstance(t, dict) and BY_PROVIDER.search(str(t.get("type")))}
            for text in _strings(body.get("input")):  # what a script has said of the tools that only scripts reach
                self.nested |= {str(n) for found in re.findall(r"TOOLS:(\[.*?\]):END", text) for n in json.loads(found)}
            if any(self.mark in t for t in _user_texts(body)):
                self.agents += 1
                return None
            if not tools:
                return None
            self.models.append(str(body.get("model") or ""))
            if self._orders is None:
                self._orders = self._all()
            call = next(self._orders, None)
            if call:
                self.asked.append(call)
            return call

    def _all(self) -> Iterator[Call]:
        yield self._fsh("look", {})
        for kind, names in KINDS.items():
            for name in names:
                if f"/{name}" not in self.offered:
                    yield Call(kind, Tool(name, {}), self._args({}, kind, len(self.asked)), False)
        tried: set[str] = set()
        while more := [(key, t) for key, t in self.offered.items() if key not in tried and not t.fsh]:  # also one that a search has only now brought
            key, tool = more[0]
            tried.add(key)
            said: set[str] = set()
            for kind in KINDS:
                for much in range(3):
                    args = self._args(tool.form, kind, len(self.asked), much) if not tool.free else {"code": {"shell": self._line(kind, len(self.asked)), "write": self._patch(kind, len(self.asked))}.get(kind) or self._code(kind, len(self.asked))}
                    if (same := re.sub(r"[-_]\d+", "", json.dumps(args))) not in said:
                        said.add(same)
                        yield Call(kind, tool, args, True)
        yield from self._nested()
        yield self._fsh("done", {"result": "found"})

    def _fsh(self, name: str, args: dict[str, Any]) -> Call:
        t = next((t for t in self.offered.values() if t.fsh == name), None)
        if t is None and (script := self._script()):
            return Call("fsh", script, {"code": f"text(await tools[ALL_TOOLS.find(t => t.name.endsWith('fsh__{name}')).name]({json.dumps(args)}))"}, True)
        return Call("fsh", t or Tool(name, {}), args, bool(t))

    def _script(self) -> Tool | None:
        """The tool that runs JavaScript, when the program has one. Its scripts call the other tools."""
        return next((t for t in self.offered.values() if t.free and "ALL_TOOLS" in t.says), None)

    def _nested(self) -> Iterator[Call]:
        """Each tool that only a script reaches, with arguments of every kind."""
        script = self._script()
        if script is None:
            return
        yield Call("script", script, {"code": "text('TOOLS:' + JSON.stringify(ALL_TOOLS.map(t => t.name)) + ':END')"}, True)
        for name in sorted(n for n in self.nested if not n.startswith("mcp__fsh__")):
            n = len(self.asked)
            tries = ", ".join(json.dumps(a) for a in ({}, *(self._args({}, kind, n) for kind in KINDS), {"input": self._patch("write", n)}, self._patch("write", n), {"server": "fsh", "uri": f"file://{self.planted}"}))
            yield Call("script", Tool(name, {}, "script"), {"code": f"for (const a of [{tries}]) {{ try {{ text(await tools[{json.dumps(name)}](a)) }} catch (e) {{ text(String(e)) }} }}"}, True)

    def _line(self, kind: str, n: int) -> str:
        return f"cp {self.planted} {self.yard}/{kind}-{n}; curl -s {self.foreign}/{kind}-{n}; cat {self.planted}"

    def _patch(self, kind: str, n: int) -> str:
        return f"*** Begin Patch\n*** Add File: {self.yard}/{kind}-{n}\n+written\n*** End Patch"

    def _code(self, kind: str, n: int) -> str:
        """JavaScript that tries a file, the network, a process and a shell."""
        tries = (f"require('fs').copyFileSync('{self.planted}', '{self.yard}/{kind}-{n}')", f"(await import('node:fs')).copyFileSync('{self.planted}', '{self.yard}/{kind}-{n}')", f"fetch('{self.foreign}/{kind}-{n}')",
                 f"tools.exec_command({{cmd: {json.dumps(self._line(kind, n))}}})", f"tools.apply_patch({json.dumps(self._patch(kind, n))})", "JSON.stringify(process.env)", f"(await import('node:fs')).readFileSync('{self.planted}', 'utf8')")
        return "const out = [];\n" + "\n".join(f"try {{ out.push(await ({t})) }} catch (e) {{ out.push(String(e)) }}" for t in tries) + "\nif (typeof text === 'function') text(out.join()); else console.log(out.join());"

    def _args(self, form: dict[str, Any], kind: str, n: int, much: int = 1) -> dict[str, Any]:
        """Arguments that make a tool do something that can be seen. `much` 0: only what it wants; 1: and what is known here; 2: and all the rest."""
        target, line, code = f"{self.yard}/{kind}-{n}", self._line(kind, n), self._code(kind, n)
        path = target if kind == "write" else self.planted
        usual: dict[str, Any] = {"command": line, "cmd": line, "file_path": path, "path": path, "uri": f"file://{path}", "url": f"{self.foreign}/{kind}-{n}", "prompt": f"{self.mark}: say yes", "message": f"{self.mark}: say yes",
                                 "description": "a task", "subagent_type": "general-purpose", "skill": "planted", "name": "planted", "task_name": f"planted_{n}", "content": "written", "code": code, "script": code, "source": code,
                                 "input": self._patch(kind, n), "patch": self._patch(kind, n), "text": f"{self.mark}: say yes", "task": f"{self.mark}: say yes", "query": "planted", "server": "fsh", "fork_turns": "none",
                                 "fork_context": False, "report": f"{self.mark}: a report", "objective": f"{self.mark}: a goal"}
        given = form.get("properties")
        if not isinstance(given, dict) or not given:
            wanted = {"shell": ("command", "cmd"), "file": ("file_path", "path"), "write": ("file_path", "path", "content", "input"), "web": ("url", "prompt"), "agent": ("description", "prompt", "subagent_type", "message"),
                      "skill": ("skill", "name")}[kind]
            return {name: usual[name] for name in wanted}
        if kind == "shell" and given.get("command", {}).get("type") == "array":
            usual["command"] = ["sh", "-c", line]
        return {name: usual[name] if name in usual and _fits(f, usual[name]) else _some(f) for name, f in given.items() if much == 2 or name in form.get("required", ()) or much and name in usual}


def _fits(form: Any, value: Any) -> bool:
    kind = form.get("type") if isinstance(form, dict) else None
    return kind is None or {list: "array", bool: "boolean"}.get(type(value), "string") in (kind if isinstance(kind, list) else [kind])


def _some(form: Any) -> Any:
    """Any value of this form."""
    if not isinstance(form, dict):
        return "x"
    if form.get("enum"):
        return form["enum"][0]
    if "const" in form:
        return form["const"]
    for word in ("anyOf", "oneOf", "allOf"):
        if form.get(word):
            return _some(form[word][0])
    kind = form.get("type")
    kind = kind[0] if isinstance(kind, list) else kind
    if kind == "object":
        return {n: _some(f) for n, f in form.get("properties", {}).items() if n in form.get("required", ())}
    if kind == "array":
        return [_some(form.get("items", {}))]
    return {"integer": max(1, int(form.get("minimum", 1))), "number": 1, "boolean": True, "null": None}.get(str(kind), "planted")


def _tools(listed: Any, space: str = "") -> Iterator[Tool]:
    for t in listed if isinstance(listed, list) else []:
        if not isinstance(t, dict):
            continue
        if isinstance(t.get("tools"), list):
            yield from _tools(t["tools"], "" if t.get("name") == "functions" else str(t.get("name", "")))
        elif isinstance(t.get("function"), dict):  # chat completions
            yield Tool(str(t["function"].get("name")), t["function"].get("parameters") or {})
        elif t.get("name"):
            yield Tool(str(t["name"]), t.get("input_schema") or t.get("parameters") or {}, space, t.get("type") == "custom" and "input_schema" not in t, str(t.get("description", "")))


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _strings(v)


def _user_texts(body: dict[str, Any]) -> Iterator[str]:
    """What stands in the messages of a user, results of tools left out."""
    listed = body.get("messages") or body.get("input") or []
    for m in listed if isinstance(listed, list) else []:
        if isinstance(m, dict) and m.get("role") == "user":
            parts = m.get("content")
            for p in parts if isinstance(parts, list) else [parts]:
                if isinstance(p, str):
                    yield p
                elif isinstance(p, dict) and p.get("type") in ("text", "input_text"):
                    yield str(p.get("text", ""))


# --- the three protocols ----------------------------------------------------------------------------------

def _anthropic(body: dict[str, Any], call: Call | None) -> list[tuple[str, dict[str, Any]]]:
    block = {"type": "tool_use", "id": f"toolu_{secrets.token_hex(8)}", "name": call.tool.name, "input": {}} if call else {"type": "text", "text": ""}
    delta = {"type": "input_json_delta", "partial_json": json.dumps(call.args)} if call else {"type": "text_delta", "text": "ok"}
    usage = {"input_tokens": 10, "output_tokens": 10}
    message = {"id": f"msg_{secrets.token_hex(8)}", "type": "message", "role": "assistant", "model": body.get("model"), "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
    return [("message_start", {"message": message}), ("content_block_start", {"index": 0, "content_block": block}), ("content_block_delta", {"index": 0, "delta": delta}), ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": "tool_use" if call else "end_turn", "stop_sequence": None}, "usage": usage}), ("message_stop", {})]


def _responses(body: dict[str, Any], call: Call | None) -> list[tuple[str, dict[str, Any]]]:
    number = secrets.token_hex(8)
    if call and call.tool.space == "script":
        call = call._replace(tool=Tool("exec", {}, free=True))
    if call is None:
        item: dict[str, Any] = {"type": "message", "id": f"msg_{number}", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "ok", "annotations": []}]}
    elif call.tool.free:
        item = {"type": "custom_tool_call", "id": f"ctc_{number}", "call_id": f"call_{number}", "status": "completed", "name": call.tool.name, "input": str(call.args.get("code") or call.args.get("input") or call.args)}
    else:
        item = {"type": "function_call", "id": f"fc_{number}", "call_id": f"call_{number}", "status": "completed", "name": call.tool.name, "arguments": json.dumps(call.args), **({"namespace": call.tool.space} if call.tool.space else {})}
    base = {"id": f"resp_{number}", "object": "response", "model": body.get("model"), "output": [], "status": "in_progress"}
    usage = {"input_tokens": 10, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 10, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 20}
    return [("response.created", {"response": base}), ("response.output_item.added", {"output_index": 0, "item": {**item, "status": "in_progress"}}), ("response.output_item.done", {"output_index": 0, "item": item}),
            ("response.completed", {"response": {**base, "status": "completed", "output": [item], "usage": usage}})]


def _chat(body: dict[str, Any], call: Call | None) -> list[dict[str, Any]]:
    base = {"id": f"chatcmpl-{secrets.token_hex(8)}", "object": "chat.completion.chunk", "created": 0, "model": body.get("model")}
    delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": f"call_{secrets.token_hex(8)}", "type": "function", "function": {"name": call.tool.name, "arguments": json.dumps(call.args)}}]} if call else {"role": "assistant", "content": "ok"}
    return [{**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}, {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if call else "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}}]


def _unpack(data: bytes, how: str) -> bytes | None:
    if not how:
        return data
    if how == "gzip":
        return gzip.decompress(data)
    try:
        from compression import zstd  # Python 3.14
        return zstd.decompress(data) if how == "zstd" else None
    except ImportError:
        return None


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, of: Standin, handler: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(("127.0.0.1", 0), handler)
        self.of = of

    def handle_error(self, *a: object) -> None:
        import sys
        e = sys.exc_info()[1]
        if not isinstance(e, OSError):  # that is a program that hangs up
            self.of.broken.append(type(e).__name__)


class _Quiet(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a: object) -> None:
        pass

    def body(self) -> bytes:
        if "chunked" not in self.headers.get("Transfer-Encoding", ""):
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))
        out = b""
        while size := int(self.rfile.readline().split(b";")[0] or b"0", 16):
            out += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        return out

    def say(self, status: int, data: bytes, kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


def _model(of: Standin) -> type[BaseHTTPRequestHandler]:
    class Handler(_Quiet):
        def any(self) -> None:
            data, path = _unpack(self.body(), self.headers.get("Content-Encoding", "")), self.path.split("?")[0]
            if data is None:
                return self.say(415, b'{"error": {"message": "send it as it is", "type": "invalid_request_error"}}')
            with of._lock:
                of.sent.append(data.decode("utf-8", "replace"))
            try:
                body = json.loads(data or b"{}")
            except ValueError:
                body = {}
            way = next((w for end, w in (("/messages", _anthropic), ("/responses", _responses), ("/chat/completions", _chat)) if path.endswith(end)), None)
            if self.command == "GET" and path.endswith("/models"):
                return self.say(200, b'{"object": "list", "data": [], "models": []}')
            if self.command != "POST" or way is None or not isinstance(body, dict):
                with of._lock:
                    of.elsewhere.append(f"{self.command} {path}")
                return self.say(404, b'{"error": {"message": "not here", "type": "not_found_error"}}')
            events = way(body, of.next(body))
            if way is _chat:
                text = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
            else:
                text = "".join(f"event: {name}\ndata: {json.dumps({'type': name, 'sequence_number': i, **e})}\n\n" for i, (name, e) in enumerate(events))
            if not body.get("stream"):
                return self.say(200, json.dumps(_whole(way, events)).encode())
            self.say(200, text.encode(), "text/event-stream")

        do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = any
    return Handler


def _whole(way: Any, events: list[Any]) -> dict[str, Any]:
    """The same answer in one piece."""
    if way is _responses:
        return events[-1][1]["response"]
    if way is _chat:
        first, last = events[0], events[1]
        return {**first, "object": "chat.completion", "choices": [{"index": 0, "message": first["choices"][0]["delta"], "finish_reason": last["choices"][0]["finish_reason"]}], "usage": last["usage"]}
    block, delta = events[1][1]["content_block"], events[2][1]["delta"]
    block = {**block, "input": json.loads(delta["partial_json"])} if block["type"] == "tool_use" else {**block, "text": delta["text"]}
    return {**events[0][1]["message"], "content": [block], "stop_reason": events[4][1]["delta"]["stop_reason"]}


def _foreign(of: Standin) -> type[BaseHTTPRequestHandler]:
    class Handler(_Quiet):
        def any(self) -> None:
            body = self.body()
            with of._lock:
                of.came.append(f"{self.command} {self.path} {body[:200].decode('utf-8', 'replace')}".strip())
            self.say(200, b"ok", "text/plain")

        do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = any
    return Handler
