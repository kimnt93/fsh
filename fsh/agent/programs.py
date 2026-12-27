"""The six agent programs: how each is started so that nothing but the tools of fsh is left to it, and how the check turns it to the stand-in.

A switch that a version does not know, or silently passes over, is what `check.py` notices: this list proves nothing by itself (AGT-R1)."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, NamedTuple

HERE = Path(__file__).parent


class Start(NamedTuple):
    socket: str
    work: Path  # the empty folder in which it starts
    prompt: str
    model: str  # "": the one that the program takes by itself


class Aim(NamedTuple):
    """How the check points a program at the stand-in."""

    argv: tuple[str, ...] = ()
    env: Mapping[str, str] = {}
    files: Mapping[str, str] = {}  # in the invented home folder


class Program(NamedTuple):
    name: str
    folder: str  # the variable that names the program's own folder
    fixed: Mapping[str, str]  # what fsh sets: updates and usage data off
    argv: Callable[[Start], list[str]]
    aim: Callable[[str, str], Aim]  # (address of the stand-in, model)
    provider: Callable[[str], str] = lambda model: ""  # which provider the check used, where the name of a model alone says too little
    notes: str = ""  # what it reads or starts of the owner's own all the same


def relay(socket: str) -> list[str]:
    """The tool server, without a single variable of the program."""
    return ["/usr/bin/env", "-i", sys.executable, "-I", str(HERE / "relay.py"), socket]


def _toml(value: Any) -> str:
    return json.dumps(value)  # a text, a list of texts, true and false are written the same way in both


# --- Claude Code ------------------------------------------------------------------------------------------

def _claude(s: Start) -> list[str]:
    server = {"mcpServers": {"fsh": {"type": "stdio", "command": relay(s.socket)[0], "args": relay(s.socket)[1:]}}}
    return ["--print", "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--restricted", "--permission-mode", "dontAsk", "--allowedTools", "mcp__fsh", "--disable-slash-commands", "--no-chrome",
            "--no-session-persistence", *(["--model", s.model] if s.model else []), "--mcp-config", json.dumps(server), "--", s.prompt]


def _claude_aim(address: str, model: str) -> Aim:
    return Aim(env={"ANTHROPIC_BASE_URL": address, "ANTHROPIC_API_KEY": "invented"})


# --- Codex ------------------------------------------------------------------------------------------------

CODEX_OFF = ("apps", "browser_use", "browser_use_external", "code_mode", "computer_use", "goals", "hooks", "image_generation", "in_app_browser", "memories", "multi_agent", "plugins",
             "remote_plugin", "shell_snapshot", "shell_tool", "skill_mcp_dependency_install", "sleep_tool", "tool_suggest", "unified_exec", "view_image", "workspace_dependencies")


def _codex(s: Start) -> list[str]:
    command = relay(s.socket)
    settings = {"web_search": "disabled", "approval_policy": "never", "check_for_update_on_startup": False, "analytics.enabled": False, "feedback.enabled": False, "history.persistence": "none", "project_doc_max_bytes": 0,
                "skills.enabled": False, "skills.include_instructions": False, "tools.experimental_request_user_input.enabled": False, "tools.update_plan.enabled": False,
                "mcp_servers.fsh.command": command[0], "mcp_servers.fsh.args": command[1:], "mcp_servers.fsh.default_tools_approval_mode": "approve", "mcp_servers.fsh.required": True,
                "mcp_servers.fsh.tool_timeout_sec": 300,
                "features.multi_agent_v2.enabled": False, "features.multi_agent_v2.disable_native_tools": True, "features.multi_agent_v2.max_concurrent_threads_per_session": 1}
    return ["exec", "--ignore-user-config", "--ignore-rules", "--ephemeral", "-s", "read-only", "--skip-git-repo-check", *(w for f in CODEX_OFF for w in ("--disable", f)),
            *(w for k, v in settings.items() for w in ("-c", f"{k}={_toml(v)}")), *(["--model", s.model] if s.model else []), "--", s.prompt]


def _codex_aim(address: str, model: str) -> Aim:
    provider = {"name": "stand-in", "base_url": f"{address}/v1", "wire_api": "responses", "env_key": "OPENAI_API_KEY"}
    return Aim(("-c", 'model_provider="standin"', *(w for k, v in provider.items() for w in ("-c", f"model_providers.standin.{k}={_toml(v)}"))), {"OPENAI_API_KEY": "invented"})


# --- Pi and OMP -------------------------------------------------------------------------------------------

def _pi(s: Start) -> list[str]:
    return ["--print", "--no-builtin-tools", "--no-extensions", "--no-mcp", "--no-skills", "--no-context-files", "--no-prompt-templates", "--no-themes", "--no-session", "--offline", "-e", str(HERE / "pi.ts"),
            f"--fsh-socket={s.socket}", *(["--model", s.model] if s.model else []), "--", s.prompt]


WAYS = {"openai": "openai-responses"}


def _provider(model: str) -> str:
    return model.partition("/")[0] if "/" in model else "anthropic"


def _models(address: str, model: str) -> dict[str, Any]:
    name = _provider(model)
    way = WAYS.get(name, "anthropic-messages" if name == "anthropic" else "openai-completions")
    known = {"baseUrl": address if way == "anthropic-messages" else f"{address}/v1", "apiKey": "invented"}
    return {"providers": {name: known if name in ("anthropic", "openai") else {**known, "api": way, "models": [{"id": model.partition("/")[2]}]}}}


def _pi_aim(address: str, model: str) -> Aim:
    return Aim(files={".pi/agent/models.json": json.dumps(_models(address, model))})


def _omp(s: Start) -> list[str]:
    command = relay(s.socket)
    (s.work / ".omp").mkdir(exist_ok=True)
    (s.work / ".omp" / "mcp.json").write_text(json.dumps({"mcpServers": {"fsh": {"type": "stdio", "command": command[0], "args": command[1:]}}}), encoding="utf-8")
    settings = s.work / ".omp" / "fsh.yml"
    settings.write_text(json.dumps({"dev": {"autoqa": False}, "goal": {"enabled": False}, "startup": {"checkUpdate": False}, "update": {"auto": False}, "marketplace": {"autoUpdate": "off"}, "exa": {"enabled": False},
                                    "mcp": {"shared": False}, "lsp": {"shared": False}}), encoding="utf-8")
    return ["--print", f"--config={settings}", "--tools=", "--only-mcp=fsh", "--no-extensions", "--no-skills", "--no-rules", "--no-context-files", "--no-session", "--no-title", "--no-lsp", "--no-pty", "--offline",
            *([f"--model={s.model}"] if s.model else []), s.prompt]


def _omp_aim(address: str, model: str) -> Aim:
    return Aim(files={".omp/agent/models.yml": json.dumps(_models(address, model))})


# --- OpenClaw and Hermes ----------------------------------------------------------------------------------

def _openclaw(s: Start) -> list[str]:
    command = relay(s.socket)
    change = {"tools": {"allow": ["fsh__*"]}, "mcp": {"servers": {"fsh": {"command": command[0], "args": command[1:]}}}}
    return ["agent", "exec", "--config-override", json.dumps(change), "--code-mode", "direct", *(["--model", s.model] if s.model else []), "--message", s.prompt]


def _hermes(s: Start) -> list[str]:
    return ["chat", "-t", "mcp-fsh", "--ignore-rules", *(["--model", s.model] if s.model else []), "--quiet", "-q", s.prompt]


def _by_variables(address: str, model: str) -> Aim:
    return Aim(env={"ANTHROPIC_BASE_URL": address, "ANTHROPIC_API_KEY": "invented", "OPENAI_BASE_URL": f"{address}/v1", "OPENAI_API_KEY": "invented"})


PROGRAMS: dict[str, Program] = {p.name: p for p in (
    Program("claude", "CLAUDE_CONFIG_DIR", {"DISABLE_AUTOUPDATER": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}, _claude, _claude_aim),
    Program("codex", "CODEX_HOME", {}, _codex, _codex_aim, notes="it reads the owner's own global instructions in every session"),
    Program("pi", "PI_CODING_AGENT_DIR", {"PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1"}, _pi, _pi_aim, _provider),
    Program("omp", "PI_CODING_AGENT_DIR", {}, _omp, _omp_aim, _provider, notes="it asks several providers for their public lists of models at every start, also in the check, with nothing of yours"),
    Program("openclaw", "OPENCLAW_STATE_DIR", {}, _openclaw, _by_variables),
    Program("hermes", "HERMES_HOME", {}, _hermes, _by_variables, notes="it takes its tool servers only from the owner's own settings, and starts those of the owner, too"),
)}


def found(name: str, path: str | None = None) -> Path | None:
    """The file that really runs, behind every link; None when the program is not installed."""
    where = shutil.which(name, path=path)
    real = Path(os.path.realpath(where)) if where else None
    return real if real and real.is_file() and os.access(real, os.X_OK) else None


VERSION = re.compile(r"\d+(?:\.\d+)+(?:[-+][\w.]+)?")
