"""What `fsh install` gives an agent program (specs/07 §2–§3): a copy of each skill in `skills/`, and the slash commands of `commands/` in its own form.
Everything made is recorded in `~/.config/finsocnet/installed.json`, with a sum for each file: only that is replaced, repaired or removed, and what the user has
put there or changed stays, with a line that says so. Nothing person-specific is exported (private_source persons stay out)."""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from fsh.core import config

REPO_ROOT = config.PACKAGE_ROOT
SKILLS = ("skills", ".agents/skills")  # where the skills stand, and where they stood until FSH-32. An older fsh made a link to each of them instead of a copy
SUMS = ".fsh.json"  # in each copy: the SHA-256 of every file that fsh wrote into it
CONFIG = Path("~/.config/finsocnet").expanduser()
MANIFEST = CONFIG / "installed.json"
HARNESSES = ["claude", "omp", "pi", "hermes", "codex", "openclaw", "shared"]


def home() -> Path:
    return Path(config.setting("INSTALL_HOME") or Path.home())


def _with_paths(text: str) -> str:
    """`$FINSOCNET_HOME` resolved. An installed package is no uv project, so its commands run without `uv run --project`."""
    if config.CHECKOUT is None:
        text = text.replace("uv run --project $FINSOCNET_HOME …", "fsh …").replace("uv run --project $FINSOCNET_HOME fsh ", "fsh ")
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
    """The skills of fsh, those for using it. A folder that somebody else's skill stands in, put there by an older fsh, is none of them."""
    theirs = _foreign(REPO_ROOT)
    return [d for d in sorted((REPO_ROOT / SKILLS[0]).iterdir()) if d.name not in theirs and (d / "SKILL.md").is_file()]


def _foreign(root: Path) -> set[str]:
    """The skills of others that an older fsh could install into its own checkout, by its list `config/skills.lock.json`. Nothing writes that list any more."""
    try:
        return set(json.loads((root / "config" / "skills.lock.json").read_text(encoding="utf-8"))["skills"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def _load_manifest() -> dict[str, Any]:
    try:
        return json.loads(MANIFEST.read_text())
    except (OSError, ValueError):
        return {}


def _save_manifest(m: dict[str, Any]) -> None:
    if m != _load_manifest():
        _put(MANIFEST, json.dumps(m, indent=1).encode())


def _sum(data: bytes) -> str:
    return sha256(data).hexdigest()


class Copy:
    """A folder with a copy of one skill, and what fsh knows of it by the sums that lie in it."""

    def __init__(self, folder: Path):
        self.folder = folder
        try:
            said = json.loads((folder / SUMS).read_text(encoding="utf-8"))["files"]
            self.sums: dict[str, list[str]] | None = {str(name): [str(x) for x in sums] for name, sums in said.items() if not Path(name).is_absolute() and ".." not in Path(name).parts}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.sums = None

    @property
    def made_by_fsh(self) -> bool:
        return not self.folder.is_symlink() and self.folder.is_dir() and self.sums is not None

    def changed(self, new: dict[str, bytes] | None = None) -> list[str]:
        """The files that are not as fsh wrote them: another text, a link, or one of the user where a new version has a file of its own. One that is gone is no change."""
        out = []
        for name in sorted({*(self.sums or {}), *(new or {})}):
            p = self.folder / name
            if any(x.is_symlink() for x in [p, *p.parents][:len(Path(name).parts)]) or p.exists() and not p.is_file():
                out.append(name)
            elif p.is_file() and _sum(p.read_bytes()) not in {*(self.sums or {}).get(name, []), *([_sum(new[name])] if new and name in new else [])}:
                out.append(name)
        return out

    def _write_sums(self, sums: dict[str, list[str]]) -> None:
        text = json.dumps({"by": "fsh install", "files": dict(sorted(sums.items()))}, indent=1) + "\n"
        if self.sums != sums or not (self.folder / SUMS).is_file():
            _put(self.folder / SUMS, text.encode())
            self.sums = sums

    def bring(self, new: dict[str, bytes]) -> None:
        """The files of today into it. Until all are there the sums name the old ones too: whatever stops this, the next install still knows each file as one of fsh."""
        self.folder.mkdir(parents=True, exist_ok=True)
        now = {name: [_sum(data)] for name, data in new.items()}
        old = self.sums or {}
        if any(not (self.folder / n).is_file() or _sum((self.folder / n).read_bytes()) != s[0] for n, s in now.items()) or old.keys() - now.keys():
            self._write_sums({n: sorted({*old.get(n, []), *now.get(n, [])}) for n in {*old, *now}})
        for name, data in new.items():
            if not (self.folder / name).is_file() or (self.folder / name).read_bytes() != data:
                _put(self.folder / name, data)
        for name in old.keys() - now.keys():
            (self.folder / name).unlink(missing_ok=True)
            _no_empty_folder((self.folder / name).parent, self.folder)
        self._write_sums(now)

    def take_away(self) -> int:
        """Every file of fsh, and the folder when nothing else is in it. A changed file stays."""
        changed, n = set(self.changed()), 0
        for name in self.sums or {}:
            if name not in changed and (self.folder / name).is_file():
                (self.folder / name).unlink()
                n += 1
                _no_empty_folder((self.folder / name).parent, self.folder)
        if not changed:
            (self.folder / SUMS).unlink(missing_ok=True)
        _no_empty_folder(self.folder, self.folder)
        return n


def _put(path: Path, data: bytes) -> None:
    """The whole file or nothing of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.fsh-new")
    try:
        new.write_bytes(data)
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)


def _no_empty_folder(folder: Path, top: Path) -> None:
    while folder == top or top in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


class Made:
    """What `fsh install` made for one harness: what the list of the last time names, as long as it is still that. What stands there now may be the user's."""

    def __init__(self, harness: str, entry: dict[str, Any], warnings: list[str] | None = None, save: Any = lambda: None):
        self.harness = harness
        self.before = [str(f) for f in entry.get("files", [])]
        self.known = {str(f): [str(x) for x in sums] for f, sums in entry.get("sums", {}).items()}  # of every file that is no part of a copy; an older fsh wrote none
        self.sums: dict[str, list[str]] = {}
        self.roots = [str(r) for r in (entry.get("repo"), *entry.get("repos", [])) if r]
        self.now: list[str] = []
        self.gone: list[str] = []  # links to skills that fsh has no more
        self.nobody_knows: list[Path] = []  # files of an older fsh that lie elsewhere now
        self.elsewhere: Path | None = None
        self.warnings: list[str] = [] if warnings is None else warnings
        self.save = save

    def owns(self, path: Path) -> bool:
        if str(path) not in self.before:
            return False
        if path.is_symlink():  # fsh linked only skills, each under its own name
            return os.readlink(path) in {str(Path(root) / place / path.name) for root in self.roots for place in SKILLS}
        if path.is_dir():  # a copy, or one that was begun
            return Copy(path).made_by_fsh or not any(path.iterdir())
        return path.is_file() and path.suffix in (".md", ".ts")  # and wrote only these

    def may_take(self, path: Path) -> bool:
        if not os.path.lexists(path) or self.owns(path) or Copy(path).made_by_fsh:
            return True
        self.warnings.append(f"{path} was not made by fsh and stays as it is; move it away and run this again to get the one of fsh")
        return False

    def may_change(self, path: Path, new: bytes | None, replace: str | None = None) -> bool:
        """May fsh write its own file anew, or take it away? One that the user has changed stays, or goes elsewhere first when they ask for that. Of a file without
        a sum nobody can tell: it goes elsewhere, too. `new`: what stands there today, None when fsh has no such file any more."""
        if not path.is_file() or path.is_symlink():
            return True
        data, name, sums = path.read_bytes(), str(path), self.known.get(str(path))
        if data == new or sums and _sum(data) in sums:
            return True
        if sums is None:
            self._put_elsewhere(path)
            self.nobody_knows.append(path)
            return True
        if new is not None and replace in (_called(path), "all"):
            self.warnings.append(f"{path}: your changed file lies in {self._put_elsewhere(path)}")
            return True
        self.now.append(name)
        self.sums[name] = sums
        self.warnings.append(f"{path}: fsh has no such file any more; you have changed it, so it stays" if new is None else
                             f"{path}: you have changed it, so it stays as it is. `fsh install {self.harness} --replace {_called(path)}` keeps your file elsewhere and brings the one of today")
        return False

    def _put_elsewhere(self, path: Path) -> Path:
        self.elsewhere = self.elsewhere or _new_place(self.harness)
        to = self.elsewhere / Path(*(path.relative_to(home()) if path.is_relative_to(home()) else path).parts[1:])  # without the dot of `.claude`
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, to)
        return self.elsewhere

    def say_what_nobody_knows(self) -> None:
        if self.nobody_knows:
            self.warnings.append(f"{len(self.nobody_knows)} file(s) of an older fsh lie in {self.elsewhere} now: it kept no sums, so nobody can tell whether you had changed them")
            self.nobody_knows = []

    def takes(self, path: Path, data: bytes | None = None) -> None:
        """On the list before it is there, and with its sum: whatever stops this install, the next one knows whose it is. `data`: of a file."""
        self.now.append(str(path))
        if data is not None:
            self.sums[str(path)] = [_sum(data)]
        if str(path) not in self.before or data is not None and _sum(data) not in self.known.get(str(path), []):
            self.save()

    def entry(self, done: bool) -> dict[str, Any]:
        """For the list. After an install that broke off, what the last one made is still fsh's."""
        if done:
            return {"files": sorted(set(self.now)), "sums": dict(sorted(self.sums.items())), "repo": str(REPO_ROOT)}
        sums = {f: sorted({*self.known.get(f, []), *self.sums.get(f, [])}) for f in sorted({*self.known, *self.sums})}
        return {"files": sorted({*self.now, *self.before}), "sums": sums, "repo": str(REPO_ROOT), "repos": sorted({*self.roots} - {str(REPO_ROOT)})}


def _called(path: Path) -> str:
    """The name of a slash command, as the user types it and as `--replace` takes it: `finsocnet:search`. The extension of omp and pi is `finsocnet`."""
    return f"finsocnet:{path.stem}" if path.parent.name == "finsocnet" else path.stem


def _write(path: Path, data: bytes, made: Made, replace: str | None) -> None:
    if not made.may_take(path):
        return
    if not made.may_change(path, data, replace):
        return
    made.takes(path, data)
    if not path.is_file() or path.read_bytes() != data:
        _put(path, data)


def _files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def _copy_skills(target_dir: Path, made: Made, harness: str, replace: str | None) -> int:
    """A copy of each skill. An unchanged copy of an older fsh is brought to the version of today, one that the user has changed stays. The links of an older
    fsh go: those skills are among the six of today."""
    names = {d.name for d in system_skills()}
    n = 0
    for folder in system_skills():
        to, new = target_dir / folder.name, _files(folder)
        if not made.may_take(to):
            continue
        copy = Copy(to)
        if changed := copy.changed(new) if to.is_dir() and not to.is_symlink() else []:
            if replace not in (folder.name, "all"):
                made.now.append(str(to))
                made.warnings.append(f"{to}: you have changed {', '.join(changed)}, so this copy stays as it is. `fsh install {harness} --replace {folder.name}` keeps your files elsewhere and brings the skill of today")
                continue
            made.warnings.append(f"{to}: your changed files lie in {_kept(copy, changed, harness)}")
        made.takes(to)
        if to.is_symlink():
            to.unlink()
        copy.bring(new)
        n += 1
    for f in made.before:
        link = Path(f)
        if link.parent != target_dir or link.name in names or not made.owns(link):
            continue
        if link.is_symlink():
            _old_link(link, made)
        elif not link.is_file():
            _old_copy(Copy(link), made)
    if made.gone:
        made.warnings.append(f"{len(made.gone)} link(s) of an older fsh are removed, docs/skills.md says which skill does their work now: {', '.join(sorted(made.gone))}")
    return n


def _new_place(what: str) -> Path:
    """For files that make room for those of today: a folder that no agent program reads."""
    n, to = 0, CONFIG / "replaced" / f"{what}-{datetime.now():%Y%m%d-%H%M%S}"
    while to.exists():
        n, to = n + 1, to.with_name(f"{to.name}-{n + 1}")
    return to


def _kept(copy: Copy, changed: list[str], harness: str) -> Path:
    """Moves what the user has changed out of the way."""
    to = _new_place(f"{harness}-{copy.folder.name}")
    for name in changed:
        parts = Path(name).parts
        links = [x for x in (Path(*parts[:i]) for i in range(1, len(parts))) if (copy.folder / x).is_symlink()]
        what = links[0] if links else Path(name)  # a folder that is a link goes as a link: what it leads to stands elsewhere, and stays there
        if os.path.lexists(copy.folder / what):
            (to / what).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(copy.folder / what, to / what)
    return to


def _old_link(link: Path, made: Made) -> None:
    to = Path(os.readlink(link))
    if (to / "SKILL.md").is_file() and to.is_relative_to(REPO_ROOT) and (link.name in _foreign(REPO_ROOT) or to.parent == REPO_ROOT / SKILLS[1]):
        made.now.append(str(link))
        made.warnings.append(f"{link.name}: a skill of somebody else that an older fsh installed into {to}. Its link stays; fsh installs and updates no such skills any more")
        return
    link.unlink()
    made.gone.append(link.name)


def _old_copy(copy: Copy, made: Made) -> None:
    changed = copy.changed()
    copy.take_away()
    if changed:
        made.now.append(str(copy.folder))
        made.warnings.append(f"{copy.folder}: fsh has no skill of this name any more; what you changed there stays: {', '.join(changed)}")
    else:
        made.warnings.append(f"{copy.folder}: fsh has no skill of this name any more; its copy is removed")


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


def _own_files(name: str) -> dict[Path, bytes]:
    """The slash commands of today, in the form of this harness."""
    h, cmds = home(), load_commands()
    if name in ("omp", "pi"):
        return {h / f".{name}" / "agent" / "extensions" / "finsocnet.ts": render_extension(cmds).encode()}
    if name != "claude":
        return {}
    base = h / ".claude" / "commands"
    return {base / "finsocnet.md" if k == "finsocnet" else base / "finsocnet" / f"{k}.md": render_claude_command(k, c).encode() for k, c in cmds.items()}


def install_one(name: str, replace: str | None = None, warnings: list[str] | None = None) -> dict[str, Any]:
    """`warnings`: a list for its lines, for whoever wants them also when it breaks off."""
    m = _load_manifest()

    def save() -> None:
        m[name] = made.entry(False)
        _save_manifest(m)
    made = Made(name, m.get(name, {}), warnings, save)
    done = False
    try:
        skills = _install(name, made, replace)
        for f in sorted({*made.before} - {*made.now}):  # a command of an older fsh
            p = Path(f)
            if made.owns(p) and p.is_file() and not p.is_symlink() and made.may_change(p, None):
                if p.exists():
                    p.unlink()
                    made.warnings.append(f"{f}: fsh has no such command any more; its file is removed")
                _no_empty_folder(p.parent, p.parent)
        done = True
    finally:
        made.say_what_nobody_knows()
        m[name] = made.entry(done)
        _save_manifest(m)
    return {"harness": name, "files": len(made.now), "skills": skills, "warnings": made.warnings}


def _install(name: str, made: Made, replace: str | None) -> int:
    h = home()
    for path, data in _own_files(name).items():
        _write(path, data, made, replace)
    if name in ("omp", "pi"):
        return 0
    root = {"claude": h / ".claude" / "skills", "hermes": h / ".hermes" / "skills" / "research", "codex": h / ".codex" / "skills", "openclaw": h / ".openclaw" / "skills",
            "shared": h / ".agents" / "skills"}[name]
    if any(root.resolve().is_relative_to(REPO_ROOT / place) for place in SKILLS):
        made.warnings.append(f"{root} is a link into {REPO_ROOT}: fsh puts nothing into its own folders. Make it a folder of its own and run this again")
        return 0
    return _copy_skills(root, made, name, replace)


def uninstall_one(name: str, warnings: list[str] | None = None) -> dict[str, Any]:
    m = _load_manifest()
    made = Made(name, m.get(name, {}), warnings)
    removed, today = 0, _own_files(name)
    for f in sorted(made.before, reverse=True):
        p = Path(f)
        if made.owns(p):
            if p.is_dir() and not p.is_symlink():
                copy = Copy(p)
                if changed := copy.changed():
                    made.warnings.append(f"{p}: what you changed there stays: {', '.join(changed)}")
                copy.take_away()
            elif not made.may_change(p, today.get(p)):
                continue
            else:
                p.unlink(missing_ok=True)
            removed += 1
            _no_empty_folder(p.parent, p.parent)
        elif os.path.lexists(p):
            made.warnings.append(f"{p} is not what fsh made there, and stays")
    made.say_what_nobody_knows()
    m.pop(name, None)
    if made.now:  # files that the user has changed: with their sums the next install still knows them
        m[name] = made.entry(True)
    _save_manifest(m)
    return {"harness": name, "removed": removed, "warnings": made.warnings}


def install_harness(name: str = "all", uninstall: bool = False, replace: str | None = None) -> list[dict[str, Any]]:
    target = name.lower().strip()
    names = HARNESSES if target == "all" else [target]
    if any(n not in HARNESSES for n in names):
        print(f"Unknown harness: {target}. Options: {', '.join(HARNESSES + ['all'])}", file=sys.stderr)
        return []
    results = []
    for n in names:
        said: list[str] = []
        try:
            r = uninstall_one(n, said) if uninstall else install_one(n, replace, said)
        except OSError as e:
            r = {"harness": n, "error": str(e), "warnings": said}
            print(f"  [WARN] {n}: {e}", file=sys.stderr)
        results.append(r)
        if "error" not in r:
            print(f"  ✓ {n}: " + (f"removed {r['removed']} thing(s) of fsh" if uninstall else f"{r['skills']} skill(s), {r['files'] - r['skills']} other file(s)"))
        for line in said:  # also when it broke off: what has gone elsewhere is not told again
            print(f"      {line}")
    return results
