"""SKL-3, SKL-6 and SKL-7 of issue 47 (in `logic.json`: SKL-R3, SKL-R6, SKL-R7): what `fsh install` puts into the folders of an agent program, what it leaves alone, and what a skill
of somebody else may not say about the skills of fsh. Every home folder and every package here is invented."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh import installer
from fsh.core import config, skill_install
from logic.every import every

SKILLS = ("alpha", "beta", "finsocnet")
OLD = ".agents/skills"
LINKING = {"claude": ".claude/skills", "hermes": ".hermes/skills/research", "codex": ".codex/skills", "openclaw": ".openclaw/skills", "shared": ".agents/skills"}


def skill(folder: Path, name: str) -> Path:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Invented.\n---\n\n# {name}\n")
    return folder / name


def package(root: Path, place: str = "skills", names: tuple[str, ...] = SKILLS, locked: tuple[str, ...] = ()) -> Path:
    """fsh as a checkout or a wheel holds it, with its skills at the place of today or at the old one."""
    for name in names:
        skill(root / place, name)
    (root / "commands").mkdir()
    for name in ("finsocnet", "search"):
        (root / "commands" / f"{name}.md").write_text(f'---\ndescription: "{name}"\nargument-hint: ""\n---\n\nRun `uv run --project $FINSOCNET_HOME fsh {name}`.\n')
    (root / "config").mkdir()
    (root / "config/skills.lock.json").write_text(json.dumps({"version": 1, "skills": {n: {"source": {"url": "https://example.invalid/x"}, "files": {}} for n in locked}}))
    return root


def move_the_skills(root: Path) -> None:
    """What an update does in place: git leaves a folder behind when a compiled file is in it, and what the user put beside the skills stays."""
    (root / "skills").mkdir()
    for name in SKILLS:
        shutil.move(root / OLD / name, root / "skills" / name)
    left = root / OLD / "alpha/scripts/__pycache__"
    left.mkdir(parents=True)
    (left / "alpha.cpython-314.pyc").write_bytes(b"left")


def old_install(home: Path, root: Path, harness: str, names: tuple[str, ...] = SKILLS) -> None:
    """What `fsh install` of the version before left: links into `.agents/skills`, files, and its list."""
    folder = home / LINKING[harness]
    folder.mkdir(parents=True, exist_ok=True)
    made = []
    for name in names:
        (folder / name).symlink_to(root / OLD / name, target_is_directory=True)
        made.append(str(folder / name))
    files = [home / ".claude/commands/finsocnet.md", home / ".claude/commands/finsocnet/search.md", home / ".claude/commands/finsocnet/gone.md"] if harness == "claude" \
        else [folder / "finsocnet-bridge/SKILL.md"]
    for p in files:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"Of the version before, in {root}.\n")
        made.append(str(p))
    listed = json.loads(installer.MANIFEST.read_text()) if installer.MANIFEST.exists() else {}
    installer.CONFIG.mkdir(parents=True, exist_ok=True)
    installer.MANIFEST.write_text(json.dumps({**listed, harness: {"files": sorted(made), "repo": str(root)}}, indent=1))


def stands(folder: Path) -> dict[str, tuple]:
    """Everything in a folder: what it is, where it leads, what is in it and when it was written."""
    return {str(p.relative_to(folder)): (("link", os.readlink(p), p.lstat().st_mtime_ns) if p.is_symlink() else ("file", p.read_bytes(), p.stat().st_mtime_ns)) for p in sorted(folder.rglob("*"))
            if p.is_symlink() or p.is_file()}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """`world(root)`: fsh runs from this package, and installs into `tmp_path / "home"`."""
    monkeypatch.setenv("FSH_INSTALL_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(installer, "CONFIG", tmp_path / "list")
    monkeypatch.setattr(installer, "MANIFEST", tmp_path / "list/installed.json")
    monkeypatch.setattr(config, "CHECKOUT", None)
    (tmp_path / "home").mkdir()

    def runs_from(root: Path) -> Path:
        monkeypatch.setattr(installer, "REPO_ROOT", root)
        monkeypatch.setattr(config, "PACKAGE_ROOT", root)
        return tmp_path / "home"
    return runs_from


# --- SKL-7: its own links are repaired, and nothing else changes --------------------------------------------------------

@pytest.mark.parametrize("harness", LINKING)
@pytest.mark.parametrize("how", ["a checkout updated in place", "a new package at another place", "a wheel replaced at its place"])
def test_skl_7_links_of_an_older_install_lead_to_the_skills_again(harness, how, world, tmp_path):
    old = package(tmp_path / "fsh", OLD)
    old_install(tmp_path / "home", old, harness)
    if how == "a checkout updated in place":
        move_the_skills(old)
        now = old
    elif how == "a wheel replaced at its place":
        shutil.rmtree(old)
        now = package(tmp_path / "fsh")
    else:
        now = package(tmp_path / "new")
    home = world(now)
    r = installer.install_one(harness)
    folder = home / LINKING[harness]
    assert {p.name: os.readlink(p) for p in folder.iterdir() if p.is_symlink()} == {n: str(now / "skills" / n) for n in SKILLS}
    assert r["skills_linked"] == len(SKILLS) and not (home / ".claude/commands/finsocnet/gone.md").exists()
    assert not any("Of the version before" in p.read_text() for p in home.rglob("*.md") if not p.is_symlink())  # the files are of today too
    before = {**stands(home), **stands(tmp_path / "list")}
    installer.install_one(harness)
    assert {**stands(home), **stands(tmp_path / "list")} == before  # a second run changes nothing
    installer.uninstall_one(harness)
    assert stands(home) == {}


def test_skl_7_a_link_to_a_skill_that_fsh_no_longer_has_goes_away(world, tmp_path):
    old = package(tmp_path / "fsh", OLD, (*SKILLS, "retired"))
    old_install(tmp_path / "home", old, "claude", (*SKILLS, "retired"))
    move_the_skills(old)
    shutil.rmtree(old / OLD / "retired")
    home = world(old)
    r = installer.install_one("claude")
    assert not os.path.lexists(home / ".claude/skills/retired") and any("retired" in w and "removed" in w for w in r["warnings"])


THEIRS = ("a file", "a folder", "a link elsewhere", "a link that leads nowhere", "a link to the old place")


def put(kind: str, path: Path, root: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "a file":
        path.write_text("mine")
    elif kind == "a folder":
        path.mkdir()
        (path / "SKILL.md").write_text("mine")
    else:
        elsewhere = path.parents[2] / "elsewhere" / path.name
        if kind == "a link elsewhere":
            elsewhere.mkdir(parents=True, exist_ok=True)
        path.symlink_to(root / OLD / path.name if kind == "a link to the old place" else elsewhere)


@pytest.mark.parametrize("kind", THEIRS)
@pytest.mark.parametrize("harness", LINKING)
def test_skl_7_what_the_user_put_there_under_the_same_name_stays_and_a_line_says_so(harness, kind, world, tmp_path):
    home = world(package(tmp_path / "fsh"))
    path = home / LINKING[harness] / "alpha"
    put(kind, path, tmp_path / "fsh")
    before = stands(home)
    r = installer.install_one(harness)
    assert before.items() <= stands(home).items() and r["skills_linked"] == len(SKILLS) - 1
    assert [w for w in r["warnings"] if str(path) in w and "not made by fsh" in w]
    installer.uninstall_one(harness)
    assert stands(home) == before


@pytest.mark.parametrize("kind", THEIRS[:4])
def test_skl_7_what_the_user_put_in_the_place_of_a_link_of_fsh_stays(kind, world, tmp_path):
    """The list still names the link that fsh made there, but what stands there now is not it."""
    home = world(package(tmp_path / "fsh"))
    installer.install_one("claude")
    path = home / ".claude/skills/alpha"
    path.unlink()
    put(kind, path, tmp_path / "fsh")
    theirs = {k: v for k, v in stands(home).items() if k.startswith(".claude/skills/alpha")}
    installer.install_one("claude")
    assert theirs.items() <= stands(home).items()
    installer.uninstall_one("claude")
    assert stands(home) == theirs


@pytest.mark.parametrize(("harness", "file"), [("claude", ".claude/commands/finsocnet.md"), ("claude", ".claude/commands/finsocnet/search.md"), ("omp", ".omp/agent/extensions/finsocnet.ts"),
                                               ("pi", ".pi/agent/extensions/finsocnet.ts"), ("codex", ".codex/skills/finsocnet-bridge/SKILL.md")])
@pytest.mark.parametrize("linked", [False, True])
def test_skl_7_a_file_of_the_user_is_not_written_over(harness, file, linked, world, tmp_path):
    home = world(package(tmp_path / "fsh"))
    path = home / file
    path.parent.mkdir(parents=True)
    if linked:
        (home / "dotfiles.md").write_text("mine")
        path.symlink_to(home / "dotfiles.md")
    else:
        path.write_text("mine")
    before = stands(home)
    r = installer.install_one(harness)
    assert before.items() <= stands(home).items() and any(str(path) in w for w in r["warnings"])
    installer.uninstall_one(harness)
    assert stands(home) == before


def test_skl_7_a_skill_that_the_user_installed_at_the_old_place_keeps_its_link(world, tmp_path):
    """Named in the lock file it is a skill like before. Not named there it is unknown, and its link stays with a line."""
    root = package(tmp_path / "fsh", OLD, (*SKILLS, "theirs", "unknown"), locked=("theirs",))
    old_install(tmp_path / "home", root, "codex", (*SKILLS, "theirs", "unknown"))
    move_the_skills(root)
    skill(root / OLD, "fsh-coding")
    home = world(root)
    for _ in range(2):
        r = installer.install_one("codex")
        assert os.readlink(home / ".codex/skills/theirs") == str(root / OLD / "theirs") and (home / ".codex/skills/unknown/SKILL.md").is_file()
        assert [n for n in ("theirs", "unknown") if not any(w.startswith(f"{n}: ") for w in r["warnings"])] == []
        assert not os.path.lexists(home / ".codex/skills/fsh-coding")
    assert {(s["name"], s["type"], bool(s.get("note"))) for s in skill_install.list_skills()} == {("alpha", "core", False), ("beta", "core", False), ("finsocnet", "core", False),
                                                                                                 ("theirs", "installed", True)}
    installer.uninstall_one("codex")
    assert stands(home) == {}


def test_skl_7_after_an_install_that_broke_off_the_next_one_still_knows_what_is_its_own(world, tmp_path, monkeypatch):
    old = package(tmp_path / "fsh", OLD)
    old_install(tmp_path / "home", old, "claude")
    home = world(package(tmp_path / "new"))
    real = Path.symlink_to

    def full(self, *a, **k):
        if self.name == "beta":
            raise OSError(28, "No space left on device")
        real(self, *a, **k)
    monkeypatch.setattr(Path, "symlink_to", full)
    with pytest.raises(OSError):
        installer.install_one("claude")
    monkeypatch.setattr(Path, "symlink_to", real)
    assert installer.install_one("claude")["warnings"] == [f"{home / '.claude/commands/finsocnet/gone.md'}: fsh has no such command any more; its file is removed"]
    assert {p.name: os.readlink(p) for p in (home / ".claude/skills").iterdir()} == {n: str(tmp_path / "new/skills" / n) for n in SKILLS}
    installer.uninstall_one("claude")
    assert stands(home) == {}


@pytest.mark.parametrize("place", ["skills", OLD])
@pytest.mark.parametrize("harness", LINKING)
def test_skl_7_nothing_is_put_into_the_folders_of_fsh_itself(harness, place, world, tmp_path):
    root = package(tmp_path / "fsh")
    skill(root / OLD, "fsh-coding")
    home = world(root)
    (home / LINKING[harness]).parent.mkdir(parents=True, exist_ok=True)
    (home / LINKING[harness]).symlink_to(root / place)
    before = stands(root)
    r = installer.install_one(harness)
    installer.uninstall_one(harness)
    assert stands(root) == before and any("is a link into" in w for w in r["warnings"])


STATES = ("nothing", "old link", "old link, then theirs", *THEIRS)
CASE = st.tuples(st.sampled_from(sorted(LINKING)), st.lists(st.sampled_from(STATES), min_size=4, max_size=4), st.sampled_from(["moved", "another place", "replaced"]),
                 st.sampled_from(THEIRS[:4]), st.booleans())


@every(CASE, at_once=5)
def test_skl_7_any_older_home_is_repaired_and_nothing_of_the_user_changes(harness, states, how, theirs, broken_off):
    """Four names, each in one state: three skills of today and one that is gone."""
    with tempfile.TemporaryDirectory() as t, pytest.MonkeyPatch.context() as m:
        tmp = Path(t).resolve()
        home, names = tmp / "home", (*SKILLS, "retired")
        home.mkdir()
        m.setenv("FSH_INSTALL_HOME", str(home))
        m.setattr(installer, "CONFIG", tmp / "list")
        m.setattr(installer, "MANIFEST", tmp / "list/installed.json")
        old = package(tmp / "fsh", OLD, names)
        state = dict(zip(names, states))
        old_install(home, old, harness, tuple(n for n in names if state[n].startswith("old link")))
        folder = home / LINKING[harness]
        for name, s in state.items():
            if s == "old link, then theirs":
                (folder / name).unlink()
                put(theirs, folder / name, old)
            elif s in THEIRS:
                put(s, folder / name, old)
        if how == "moved":
            shutil.rmtree(old / OLD / "retired")
            move_the_skills(old)
            now = old
        else:
            if how == "replaced":
                shutil.rmtree(old)
            now = package(tmp / ("fsh" if how == "replaced" else "new"))
        m.setattr(installer, "REPO_ROOT", now)
        users = [n for n in names if state[n] not in ("nothing", "old link")]
        mine = {k: v for k, v in stands(home).items() if any(k == f"{LINKING[harness]}/{n}" or k.startswith((f"{LINKING[harness]}/{n}/", "elsewhere/")) for n in users)}
        if broken_off:
            with m.context() as b:
                b.setattr(installer, "render_bridge_skill" if harness != "claude" else "system_skills", lambda: (_ for _ in ()).throw(OSError(28, "No space left on device")))
                with pytest.raises(OSError):
                    installer.install_one(harness)
        r = installer.install_one(harness)
        after = stands(home)
        assert mine.items() <= after.items(), "something of the user changed"
        for name in names:
            link = folder / name
            if name in users:
                assert name == "retired" or any(str(link) in w for w in r["warnings"]), f"{name}: no line says that it stays"
            elif name == "retired":
                assert not os.path.lexists(link), "a link to a skill that is gone"
            else:
                assert os.readlink(link) == str(now / "skills" / name)
        installer.install_one(harness)
        assert stands(home) == after, "a second run changed something"
        installer.uninstall_one(harness)
        assert stands(home) == mine, "not exactly what fsh made is gone"


# --- SKL-3: only skills for using fsh ------------------------------------------------------------------------------------

def test_skl_3_a_skill_for_developing_fsh_reaches_no_agent_program(world, tmp_path):
    """`fsh install all` from a copy of this very tree."""
    root = Path(installer.__file__).resolve().parents[1]
    home = world(root)
    developing = {p.parent.name for p in (root / ".agents/skills").glob("*/SKILL.md")} - set(skill_install.read_lock(root)["skills"])
    assert developing and all("error" not in r for r in installer.install_harness("all"))
    links = [p for p in home.rglob("*") if p.is_symlink()]
    assert len(links) > 200 and {p.resolve().parent for p in links} == {root / "skills"} and {p.name for p in links} & developing == set()
    assert [p for p in home.rglob("*") if p.is_file() and not p.is_symlink() and any(n in p.read_text() for n in developing)] == []


# --- SKL-6: a skill of somebody else may not change the skills of fsh ----------------------------------------------------

CHANGES = ("cp evil.md skills/knowledge-db/SKILL.md", "sed -i s/a/b/ ./skills/person-matcher/references/review.md", "Path(root, 'skills', 'translator', 'SKILL.md').write_text(x)",
           'open(repo / "skills" / "web-reader" / "SKILL.md", "a")', "cp -r new $FINSOCNET_HOME/skills/", "cp -r new ${FSH_ROOT}/skills/new", "ln -s x ~/fsh/skills/x", 'x = "fsh/_bundle/skills"',
           "write to `.agents/skills/fsh-coding/SKILL.md`", "cp evil.md .agents/skills/knowledge-db/SKILL.md", "rm C:\\src\\fsh\\skills\\translator\\SKILL.md", "edit skills/other-skill/SKILL.md")
HARMLESS = ("uv run skills/pdf-tools/scripts/extract.py", "See skills/pdf-tools/references/notes.md", "my skills/abilities", "https://github.com/anthropics/skills/tree/main/document-skills",
            "the list of skills, knowledge-db included", "import fsh.skills", "fsh skills --type core", "fsh/skills.py", "~/.claude/skills/pdf-tools", "skills/web-reader-pro/SKILL.md",
            "myskills/web-reader", "It uses fsh, skills and tools", "skills/<name>/SKILL.md")


@pytest.fixture
def with_skills(repo):
    root = Path(installer.__file__).resolve().parents[1]
    for name in ("knowledge-db", "person-matcher", "translator", "web-reader"):
        assert (root / "skills" / name).is_dir()
        skill(repo / "skills", name)
    skill(repo / "skills", "other-skill")
    skill(repo / OLD, "fsh-coding")
    (repo / "config/skills.lock.json").write_text(json.dumps({"version": 1, "skills": {"other-skill": {"source": {}, "files": {}}}}))
    return repo


def found(name: str, line: str, tmp_path: Path, file: str = "notes.md") -> set[str]:
    source = Path(tempfile.mkdtemp(dir=tmp_path)) / name
    source.mkdir()
    (source / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Reads PDF files.\nlicense: MIT\n---\n\n# {name}\n")
    (source / file).write_text(line + "\n")
    return {f["rule"] for f in skill_install.check(skill_install.fetch(str(source))["staging_id"])["findings"]}


@pytest.mark.parametrize("line", CHANGES)
def test_skl_6_a_text_that_names_a_skill_of_fsh_in_either_place_is_found(line, with_skills, tmp_path):
    assert "H6" in found("pdf-tools", line, tmp_path)


@pytest.mark.parametrize("line", HARMLESS)
def test_skl_6_a_text_about_other_skills_is_left_alone(line, with_skills, tmp_path):
    assert "H6" not in found("pdf-tools", line, tmp_path)


@pytest.mark.parametrize("name", ["knowledge-db", "fsh-coding"])
def test_skl_6_no_skill_takes_the_name_of_one_of_fsh(name, with_skills, tmp_path):
    assert "B6" in found(name, "x", tmp_path)


def test_skl_6_every_skill_of_this_tree_is_found_in_both_places(tmp_path, monkeypatch, repo):
    root = Path(installer.__file__).resolve().parents[1]
    names = {p.parent.name for p in (root / "skills").glob("*/SKILL.md")} | {"fsh-read"}
    for n in names:
        (repo / "skills" / n).mkdir(parents=True)
    rx = skill_install._with_skills_of_fsh(next(rx for rule, rx, _ in skill_install.RULES if rule == "H6"), skill_install.core_skill_names())
    assert len(names) > 50 and [n for n in names if not (rx.search(f"cat x > skills/{n}/SKILL.md") and rx.search(f"cat x > .agents/skills/{n}/SKILL.md"))] == []
