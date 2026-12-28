"""Harness registration (specs/07 §2–§3): renders the slash commands in `commands/` for every harness and links the system
skills from `skills/` (symlinks, never copies). Everything created is recorded in `~/.config/finsocnet/installed.json`: only that is
replaced, repaired or removed, and a file or link of the user with the same name stays, with a line that says so. Nothing
person-specific is exported (private_source persons stay out)."""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from fsh.core import config

REPO_ROOT = config.PACKAGE_ROOT
SKILLS = ("skills", ".agents/skills")  # where the skills stand, and where they stood until FSH-32: a link of an older install leads there
CONFIG = Path("~/.config/finsocnet").expanduser()
MANIFEST = CONFIG / "installed.json"
HARNESSES = ["claude", "omp", "pi", "hermes", "codex", "openclaw", "shared"]


def home() -> Path:
    return Path(config.setting("INSTALL_HOME") or Path.home())


def _with_paths(text: str) -> str:
    """`$FINSOCNET_HOME` resolved, and the full path of a script: a folder `skills/` where the agent stands is somebody else's. An installed
    package is no uv project, so its commands run without `uv run --project`."""
    text = text.replace("uv run --project $FINSOCNET_HOME skills/", "uv run --project $FINSOCNET_HOME $FINSOCNET_HOME/skills/")
    if config.CHECKOUT is None:
        for a, b in (("fsh ", "fsh "), ("$FINSOCNET_HOME/skills/", f"{shlex.quote(sys.executable)} $FINSOCNET_HOME/skills/"), ("…", "fsh …")):
            text = text.replace(f"uv run --project $FINSOCNET_HOME {a}", b)
    return text.replace("$FINSOCNET_HOME", str(REPO_ROOT))


def load_commands() -> dict[str, dict[str, str]]:
    """`commands/<name>.md` -> {name: {description, argument_hint, body}} with $FINSOCNET_HOME, the folder of the package, resolved."""
    out: dict[str, dict[str, str]] = {}
    for p in sorted((REPO_ROOT / "commands").glob("*.md")):
        text = p.read_text(encoding="utf-8")
        _, fm, body = text.split("---", 2)
        meta = {}
        for line in fm.strip().splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip().strip('"')
        out[p.stem] = {"description": meta.get("description", ""), "argument_hint": meta.get("argument-hint", ""), "body": _with_paths(body.strip())}
    return out


def system_skills() -> list[Path]:
    from fsh.core.skill_install import skill_dirs
    return skill_dirs(REPO_ROOT)


def _load_manifest() -> dict[str, Any]:
    try:
        return json.loads(MANIFEST.read_text())
    except (OSError, ValueError):
        return {}


def _save_manifest(m: dict[str, Any]) -> None:
    if m != _load_manifest():
        CONFIG.mkdir(parents=True, exist_ok=True)
        MANIFEST.write_text(json.dumps(m, indent=1))


class Made:
    """What `fsh install` made for one harness: what the list of the last time names, as long as it is still that. What stands there now may be the user's."""

    def __init__(self, entry: dict[str, Any]):
        self.before = [str(f) for f in entry.get("files", [])]
        self.roots = [str(r) for r in (entry.get("repo"), *entry.get("repos", [])) if r]
        self.now: list[str] = []
        self.warnings: list[str] = []

    def owns(self, path: Path) -> bool:
        if str(path) not in self.before:
            return False
        if path.is_symlink():  # fsh links only skills, each under its own name
            return os.readlink(path) in {str(Path(root) / place / path.name) for root in self.roots for place in SKILLS}
        return path.is_file() and path.suffix in (".md", ".ts")  # and writes only these

    def may_take(self, path: Path) -> bool:
        if not os.path.lexists(path) or self.owns(path):
            return True
        self.warnings.append(f"{path} was not made by fsh and stays as it is; move it away and run this again to get the one of fsh")
        return False

    def entry(self, done: bool) -> dict[str, Any]:
        """For the list. After an install that broke off, what the last one made is still fsh's."""
        if done:
            return {"files": sorted(set(self.now)), "repo": str(REPO_ROOT)}
        return {"files": sorted({*self.now, *self.before}), "repo": str(REPO_ROOT), "repos": sorted({*self.roots} - {str(REPO_ROOT)})}


def _write(path: Path, content: str, made: Made) -> None:
    if not made.may_take(path):
        return
    if not path.is_file() or path.read_bytes() != content.encode():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    made.now.append(str(path))


def _link_skills(target_dir: Path, made: Made) -> int:
    """A link to each skill for using fsh. A link of an older install is led to the place of today, and goes away when its skill is gone."""
    skills = {d.name: d for d in system_skills()}
    n = 0
    for name, folder in skills.items():
        link = target_dir / name
        right = link.is_symlink() and os.readlink(link) == str(folder)
        if right and str(link) not in made.before:  # the user's own, and just what fsh would make
            n += 1
            continue
        if not right:
            if not made.may_take(link):
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            if link.is_symlink():
                link.unlink()
            link.symlink_to(folder, target_is_directory=True)
        made.now.append(str(link))
        n += 1
        if folder.parent != REPO_ROOT / SKILLS[0]:
            made.warnings.append(f"{name}: installed by you, lies in {folder}, the old place; the link leads there, and its next update moves it to {REPO_ROOT / SKILLS[0]}")
    for f in made.before:
        link = Path(f)
        if link.parent != target_dir or link.name in skills or not link.is_symlink() or not made.owns(link):
            continue
        to = Path(os.readlink(link))
        if to.parent == REPO_ROOT / SKILLS[1] and (to / "SKILL.md").is_file():  # no skill of fsh, so somebody put it there
            made.now.append(f)
            made.warnings.append(f"{link.name}: a skill in {to}, the old place, that config/skills.lock.json does not name; the link stays. Install it again with the skill skill-installer")
            continue
        link.unlink()
        made.warnings.append(f"{link.name}: fsh has no skill of this name any more; its link {link} is removed")
    return n


def render_claude_command(name: str, c: dict[str, str]) -> str:
    hint = f'argument-hint: "{c["argument_hint"]}"\n' if c["argument_hint"] else ""
    return f"---\ndescription: \"{c['description']}\"\n{hint}---\n\n{c['body']}\n"


def render_extension(commands: dict[str, dict[str, str]]) -> str:
    table = json.dumps({k: {"description": v["description"], "hint": v["argument_hint"], "body": v["body"]} for k, v in commands.items()}, indent=2, ensure_ascii=False)
    return f"""// Generated by `fsh install` from commands/*.md — do not edit.
const COMMANDS: Record<string, {{ description: string; hint: string; body: string }}> = {table};

interface Ctx {{
  ui?: {{ notify?: (message: string, level?: "info" | "warning" | "error") => void }};
  session?: {{ sendUserMessage?: (message: string) => void }};
  reply?: (message: string) => void;
  send?: (msg: {{ role: string; content: string }}) => void;
}}

export default function (harness: unknown): void {{
  const api = harness as {{ registerCommand?: (name: string, o: {{ description: string; handler: (args: string, ctx: Ctx) => Promise<void> }}) => void }};
  if (!api || typeof api.registerCommand !== "function") return;
  api.registerCommand("finsocnet", {{
    description: "fsh: " + Object.keys(COMMANDS).filter((k) => k !== "finsocnet").map((k) => "/finsocnet " + k).join(", "),
    handler: async (args: string, ctx: Ctx): Promise<void> => {{
      const raw = (args || "").trim();
      const [first, ...rest] = raw.split(/\\s+/);
      const name = raw && COMMANDS[first] && first !== "finsocnet" ? first : "finsocnet";
      const arguments_ = name === "finsocnet" && raw ? raw : rest.join(" ");
      const text = COMMANDS[name].body.replace(/\\$ARGUMENTS/g, arguments_);
      if (ctx.session?.sendUserMessage) ctx.session.sendUserMessage(text);
      else if (ctx.reply) ctx.reply(text);
      else if (ctx.send) ctx.send({{ role: "user", content: text }});
    }},
  }});
}}
"""


def render_bridge_skill() -> str:
    src = (REPO_ROOT / "skills" / "finsocnet" / "SKILL.md").read_text(encoding="utf-8")
    cmds = load_commands()
    table = "\n".join(f"| `/finsocnet:{k}` {v['argument_hint']} | {v['description']} |" for k, v in cmds.items() if k != "finsocnet")
    return _with_paths(src) + f"\n\n## Installed commands (generated)\n\n| Command | What it does |\n|---|---|\n{table}\n\nFINSOCNET_HOME = `{REPO_ROOT}`; run commands with `" + _with_paths("uv run --project $FINSOCNET_HOME …") + "`.\n"


def install_one(name: str) -> dict[str, Any]:
    m = _load_manifest()
    made = Made(m.get(name, {}))
    done = False
    try:
        skills = _install(name, made)
        for f in sorted({*made.before} - {*made.now}):  # a command of an older fsh
            if made.owns(Path(f)) and not Path(f).is_symlink():
                Path(f).unlink()
                made.warnings.append(f"{f}: fsh has no such command any more; its file is removed")
        done = True
    finally:
        m[name] = made.entry(done)
        _save_manifest(m)
    return {"harness": name, "files": len(made.now), "skills_linked": skills, "warnings": made.warnings}


def _install(name: str, made: Made) -> int:
    h = home()
    cmds = load_commands()
    if name in ("omp", "pi"):
        _write(h / f".{name}" / "agent" / "extensions" / "finsocnet.ts", render_extension(cmds), made)
        return 0
    root = {"claude": h / ".claude" / "skills", "hermes": h / ".hermes" / "skills" / "research", "codex": h / ".codex" / "skills", "openclaw": h / ".openclaw" / "skills",
            "shared": h / ".agents" / "skills"}[name]
    if name == "claude":
        base = h / ".claude" / "commands"
        _write(base / "finsocnet.md", render_claude_command("finsocnet", cmds["finsocnet"]), made)
        for k, c in cmds.items():
            if k != "finsocnet":
                _write(base / "finsocnet" / f"{k}.md", render_claude_command(k, c), made)
    if any(root.resolve().is_relative_to(REPO_ROOT / place) for place in SKILLS):
        made.warnings.append(f"{root} is a link into {REPO_ROOT}: fsh puts nothing into its own folders. Make it a folder of its own and run this again")
        return 0
    if name != "claude":
        _write(root / "finsocnet-bridge" / "SKILL.md", render_bridge_skill().replace("name: finsocnet\n", "name: finsocnet-bridge\n", 1), made)
    return _link_skills(root, made)


def uninstall_one(name: str) -> dict[str, Any]:
    m = _load_manifest()
    made = Made(m.get(name, {}))
    removed = 0
    for f in sorted(made.before, reverse=True):
        p = Path(f)
        if made.owns(p):
            p.unlink()
            removed += 1
            try:
                p.parent.rmdir()
            except OSError:
                pass
        elif os.path.lexists(p):
            made.warnings.append(f"{p} is not what fsh made there, and stays")
    m.pop(name, None)
    _save_manifest(m)
    return {"harness": name, "removed": removed, "warnings": made.warnings}


def install_harness(name: str = "all", uninstall: bool = False) -> list[dict[str, Any]]:
    target = name.lower().strip()
    names = HARNESSES if target == "all" else [target]
    if any(n not in HARNESSES for n in names):
        print(f"Unknown harness: {target}. Options: {', '.join(HARNESSES + ['all'])}", file=sys.stderr)
        return []
    results = []
    for n in names:
        try:
            r = uninstall_one(n) if uninstall else install_one(n)
        except OSError as e:
            r = {"harness": n, "error": str(e)}
            print(f"  [WARN] {n}: {e}", file=sys.stderr)
        results.append(r)
        if "error" not in r:
            print(f"  ✓ {n}: " + (f"removed {r['removed']} file(s)" if uninstall else f"{r['files']} file(s), {r['skills_linked']} skill link(s)"))
            for line in r["warnings"]:
                print(f"      {line}")
    return results
