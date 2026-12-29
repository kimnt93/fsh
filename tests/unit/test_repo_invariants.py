"""Final acceptance checklist of specs/08-phases.md as executable checks."""

from __future__ import annotations

import ast
import json
import re
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / "skills"  # for using fsh
DEVELOPING = ROOT / ".agents" / "skills"  # for developing it
PY = [p for d in ("fsh", "skills", ".agents") for p in (ROOT / d).rglob("*.py") if "__pycache__" not in p.parts]


def frontmatter(p: Path) -> dict:
    text = p.read_text(encoding="utf-8")
    assert text.startswith("---"), p
    return yaml.safe_load(text.split("---", 2)[1])


def test_sqlite_only_no_vector_stack():
    bad = re.compile(r"chromadb|sentence_transformers|SentenceTransformer|vector_store")  # the grep of specs/08 Phase 0
    offenders = [str(p.relative_to(ROOT)) for p in PY if bad.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
    deps = (ROOT / "pyproject.toml").read_text()
    assert not re.search(r"chromadb|sentence-transformers|torch|faiss|duckduckgo-search", deps)
    assert not (ROOT / "data" / "chroma_db").exists()


def test_no_llm_sdk_in_any_script():
    bad = re.compile(r"^\s*(import|from)\s+(anthropic|openai|litellm|google\.generativeai|ollama|mistralai|cohere)\b", re.M)
    assert [str(p.relative_to(ROOT)) for p in PY if bad.search(p.read_text(encoding="utf-8"))] == []


def test_every_package_that_the_code_imports_is_one_that_fsh_asks_for():
    """A package that another one happens to bring is gone on the day fsh stops asking for the other one, and only a fresh install shows it."""
    named = {"PIL": "pillow", "docx": "python-docx", "dotenv": "python-dotenv", "yaml": "pyyaml"}
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    name = re.compile(r"[a-z0-9-]+")
    asked = {name.match(d)[0] for d in project["dependencies"]}
    extra = {name.match(d)[0] for group in project["optional-dependencies"].values() for d in group}
    needs = {p["name"]: {d["name"] for d in p.get("dependencies", ())} for p in tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]}
    assert asked <= set(needs)
    known = asked | extra | needs["fastembed"] | needs["jsonschema"]  # numpy and onnxruntime are what the first computes with, referencing what the second takes a reference as
    imported: dict[str, str] = {}
    for p in (ROOT / "fsh").rglob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            whole = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
            imported |= {m.split(".")[0]: str(p.relative_to(ROOT)) for m in whole}
    python = sys.stdlib_module_names | {"compression"}  # since 3.14; an older Python never comes to that line
    away = {m: p for m, p in imported.items() if m not in python and m != "fsh" and named.get(m, m.replace("_", "-")) not in known}
    assert "rich" in imported and away == {}


def test_only_the_browser_package_starts_a_browser():
    bad = re.compile(r"chromium\.launch\(|launch_persistent_context\(|\.new_context\(")
    scan = [p for p in PY if p.parent != ROOT / "fsh" / "browser"]
    assert [str(p.relative_to(ROOT)) for p in scan if bad.search(p.read_text(encoding="utf-8"))] == []


def test_every_skill_has_valid_agentskills_frontmatter():
    for d in sorted([*SKILLS.iterdir(), *DEVELOPING.iterdir()]):
        if not d.is_dir() or not any(p.is_file() and "__pycache__" not in p.parts for p in d.rglob("*")):  # git leaves an emptied folder behind
            continue
        fm = frontmatter(d / "SKILL.md")
        assert fm["name"] == d.name and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", d.name) and len(d.name) <= 64, d.name
        assert 20 < len(fm["description"]) <= 1024, d.name
        assert len(str(fm.get("compatibility", ""))) <= 500, d.name


def living_texts() -> dict[str, str]:
    """What users and agents read today. `specs/` and `docs/goals/` keep the record of what was built before."""
    found = [*(ROOT / "skills").rglob("*.md"), *(ROOT / ".agents").rglob("*.md"), *(ROOT / "commands").glob("*.md"), *(ROOT / "docs").glob("*.md"), *(ROOT / "config").glob("*.yaml"),
             *(ROOT / n for n in ("README.md", "AGENTS.md", "INSTALL.md", ".env.example", "install.sh", "Makefile", "Dockerfile", "docker-compose.yaml", "docker-entrypoint.sh"))]
    return {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in found}


def test_texts_only_name_scripts_that_exist():
    there = {p.name for p in PY} | {p.name for d in ("bench", "docs", "scripts", "logic", "tests") for p in (ROOT / d).rglob("*.py")}
    texts = living_texts()
    assert len(texts) > 80
    assert {f"{name}: {m}" for name, t in texts.items() for m in re.findall(r"\b[\w-]+\.py\b", t) if m not in there} == set()


def test_nothing_proposes_a_removed_way_into_a_site():
    """No open browser port, no login copied by a program (the user brings one: `fsh site import`), no proxy, no other network, in texts and in the messages of the code."""
    bad = re.compile(r"9222|CDP_URL|connect_over_cdp|XVFB_DISPLAY|session (export|push|init-local)\b(?! was sent)|session_bridge|cookies-from-browser|cookiefile|age1|"
                     r"FSH_PROXY|socks5|(different|another|other) network\b|residential|home IP|rookiepy|npx")
    texts = {**living_texts(), **{str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in (ROOT / "fsh").rglob("*.py")}}
    texts = {n: t for n, t in texts.items() if n not in ("fsh/core/caller.py", "fsh/core/outside.py")}  # they look for such things in others
    assert {f"{n}: {m.group(0)}" for n, t in texts.items() for m in bad.finditer(t)} == set()


def test_the_pages_of_steps_are_no_skill():
    """They are read by `fsh/browser/steps.py` and by nobody else, and nothing in the folder can run."""
    assert {p.suffix for p in (SKILLS / "fsh-read" / "sites").iterdir()} == {".md"} and not list((SKILLS / "fsh-read" / "sites").rglob("SKILL.md"))


def test_no_person_skill_folders_and_every_folder_is_core_or_locked():
    lock = json.loads((ROOT / "config" / "skills.lock.json").read_text())["skills"]
    people = {p.stem for p in (ROOT / "data" / "persons").glob("*.json")} if (ROOT / "data" / "persons").exists() else set()
    person_like = re.compile(r"(minervini|qullamaggie|breitstein|lewis-kelly|humbled|bellafiore|smb-capital|trader-dante|peter-brandt|chat-with-traders|furey)")
    names = [d.name for d in SKILLS.iterdir() if d.is_dir()]
    assert [n for n in [*names, *(d.name for d in DEVELOPING.iterdir())] if person_like.search(n) or n in people] == []
    core = {n for n in names if n not in lock}
    assert core == {"fsh", "fsh-read", "fsh-cards", "fsh-people", "fsh-answer", "fsh-improve"}
    for n in lock:
        assert (SKILLS / n).exists(), f"locked skill {n} missing on disk"


def test_env_example_has_no_credentials_and_no_vector_settings():
    keys = {l.split("=")[0].strip().lstrip("# ").strip() for l in (ROOT / ".env.example").read_text().splitlines() if "=" in l}
    removed = {"X_AUTH_TOKEN", "X_USERNAME", "X_PASSWORD", "X_SESSION_FILE", "REDDIT_USERNAME", "REDDIT_PASSWORD", "REDDIT_SESSION_FILE", "MEDIUM_SID", "MEDIUM_UID", "MEDIUM_SESSION_FILE",
               "CHROMA_PERSIST_DIR", "EMBEDDING_PROVIDER", "EMBEDDING_MODEL", "HEADLESS_BROWSER"}
    assert keys & removed == set()
    assert not list(SKILLS.rglob("*.py"))


def test_docs_describe_v2_only():
    for name in ("AGENTS.md", "README.md"):
        t = (ROOT / name).read_text(encoding="utf-8")
        assert not re.search(r"(?i)chroma|hypothesis-miner|user-skill-synthesizer|vector-search|rag-search|login_x|X_PASSWORD|sentence-transformers", t), name
        assert "knowledge.db" in t and "Knowledge Card" in t, name


def test_slash_command_sources_are_complete():
    names = {p.stem for p in (ROOT / "commands").glob("*.md")}
    assert {"finsocnet", "search", "card", "person", "strategy", "compare", "explore", "explore-step", "explore-person", "mine", "gaps", "improve", "feedback", "skills"} == names
    for p in (ROOT / "commands").glob("*.md"):
        assert frontmatter(p).get("description"), p.name


def test_schema_files_are_valid_json_schema():
    from jsonschema import Draft202012Validator
    for p in (ROOT / "fsh" / "core" / "schemas").glob("*.schema.json"):
        Draft202012Validator.check_schema(json.loads(p.read_text()))


def test_installer_renders_every_harness_and_uninstalls_cleanly(tmp_path, monkeypatch):
    from fsh import installer
    monkeypatch.setenv("FSH_INSTALL_HOME", str(tmp_path))
    monkeypatch.setattr(installer, "CONFIG", tmp_path / "cfg")
    monkeypatch.setattr(installer, "MANIFEST", tmp_path / "cfg" / "installed.json")
    res = installer.install_harness("all")
    assert {r["harness"] for r in res} == set(installer.HARNESSES) and all("error" not in r for r in res)
    claude = tmp_path / ".claude" / "commands"
    assert (claude / "finsocnet.md").exists() and (claude / "finsocnet" / "search.md").read_text().count("$ARGUMENTS") >= 1
    copy = tmp_path / ".claude" / "skills" / "fsh"
    assert not copy.is_symlink() and (copy / "SKILL.md").read_bytes() == (SKILLS / "fsh" / "SKILL.md").read_bytes()
    ts = (tmp_path / ".omp" / "agent" / "extensions" / "finsocnet.ts").read_text()
    assert "registerCommand" in ts and '"strategy"' in ts and str(ROOT) in ts
    assert (tmp_path / ".codex" / "skills" / "fsh-cards" / "SKILL.md").is_file()
    installer.install_harness("all")  # idempotent
    installer.install_harness("all", uninstall=True)
    leftovers = [p for p in tmp_path.rglob("*") if p.is_file() or p.is_symlink()]
    assert [str(p) for p in leftovers if "cfg" not in p.parts] == []
