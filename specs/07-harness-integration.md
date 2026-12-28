# 07 — Harness Integration, CLI and TUI

fsh is used through AI harnesses. The skills in `skills/` are the main interface; the `fsh` CLI is the shared entry point for scripts, the browser, and installation.

---

## 1. `fsh` CLI (Python package `fsh/`)

| Command | Runs on | Purpose |
|---|---|---|
| `fsh kb …` | remote | database CLI (01 §6) |
| `fsh eval …` | remote | evaluation (06 §3) |
| `fsh explore add <target> [--priority]` | remote | user seed → `explore_queue` |
| `fsh review list|decide --type person` | remote | whom a text means: the questions, best hints first, and the answers: an agent's is a proposal, except a `new` that may stand (03 §5.2) |
| `fsh persons review` | remote | the owner answers the same questions one by one, in a terminal; without one it only lists (03 §5.2); `--answers '…'` stores what they answered on the page of the dashboard (15 §2.1) |
| `fsh feedback <type> <id> <+1|-1> [comment]` | remote | user feedback |
| `fsh session init-local|export|push` | **local** | session bridge, local side (04 §3) |
| `fsh install <harness|all>` | remote (and local if the user runs a harness locally against a remote over SSH) | register harness integrations (§2) |
| `fsh tui` | remote | Textual TUI: stats, search, person rulebooks, gaps, queue, sessions |
| `fsh home [move]` | everywhere | the home folder in use and why; copy it to another folder (00 §6) |
| `fsh` (no args) | remote | `kb stats` in text form |

Remove from the CLI: `vector_search`, `rag_search` (old `finsocnet/search.py`), Chroma stats, `hypotheses` listing (replaced by cards).

`install.sh` installs the package with `uv tool install` so `fsh` works outside the repo (`finsocnet` starts the same program until 2027-06-30).

---

## 2. Harness Registration

Unchanged targets:

| Harness | Path |
|---|---|
| Claude Code | `~/.claude/commands/finsocnet.md` (+ optional `~/.claude/skills/` symlinks to `skills/*`) |
| OMP | `~/.omp/agent/extensions/finsocnet.ts` |
| Pi Coding Agent | `~/.pi/agent/extensions/finsocnet.ts` |
| Hermes | `~/.hermes/skills/research/finsocnet/` |
| OpenAI Codex | `~/.codex/skills/finsocnet/` |
| OpenClaw | `~/.openclaw/skills/finsocnet/` |

Installer rules:
- Generated files reference the repo path (`FINSOCNET_HOME`) and run commands with `uv run --project $FINSOCNET_HOME …`; an installed package without a checkout renders `fsh …` and the path of its own skills instead.
- For harnesses that support agentskills.io skills, install **symlinks** to `skills/<skill>` (system skills only); do not copy, so updates apply immediately. A skill for developing fsh (`.agents/skills/fsh-*`) is never linked, and the package does not hold it (`SKL-3`).
- `~/.config/finsocnet/installed.json` lists what was made for each harness, also after an install that broke off. Something is fsh's own when the list names it and it is still what fsh makes: a link into the skills of the fsh that the list names, or a rendered file. Only that is replaced, repaired or removed. Everything else with the same name stays, and a line says so (`SKL-7`).
- An older fsh had its skills in `.agents/skills/`. `fsh install` leads its own links from there to `skills/`, and removes one whose skill is gone. A second run changes nothing. A skill that `config/skills.lock.json` names and that still lies there is used there; its next update moves it.
- Nothing is written into the skill folders of fsh itself, when a folder of a harness is a link to them.
- `fsh install --uninstall <harness>` removes what it created.
- Persons with `visibility='private_source'` are excluded from anything the installer exports or caches.

---

## 3. Slash Commands

Defined once in `commands/` (source of truth) and rendered per harness by the installer.

| Command | Behaviour |
|---|---|
| `/finsocnet` | `kb stats` summary: persons, sources, contents by status, cards, citations, consensus top 10, open gaps, queue, session health |
| `/finsocnet:search <question>` | run `knowledge-search` (03 §4) |
| `/finsocnet:card <id>` | `kb card get <id> --citations --links` rendered with links and timestamps |
| `/finsocnet:person <id or name>` | profile, aliases, appearances, `person_stats` |
| `/finsocnet:strategy <person> [category] [--rebuild]` | `kb skill get … --render markdown`; `--rebuild` runs `person-skill-synthesizer` first |
| `/finsocnet:compare <person,person> <topic>` | `person-skills-explorer` compare procedure |
| `/finsocnet:explore <target>` | `fsh explore add` + one `source-explorer` step for it |
| `/finsocnet:explore-step` | one `source-explorer` step (for loops/schedules) |
| `/finsocnet:mine <content_id>` | run `market-idea-miner` on one content |
| `/finsocnet:gaps` | open gaps with asked counts |
| `/finsocnet:improve` | one `self-improver` run; reports proposals and branches |
| `/finsocnet:feedback <type> <id> <+1|-1> [comment]` | records feedback |
| `/finsocnet:skills` | `skill_installer.py list`: core vs installed skills, version, source, locally modified, outdated |
| `/finsocnet:install-skill <link>` | `skill-installer` install procedure (§5) |

Removed: `/finsocnet:rag`, `/finsocnet:view <hypothesis id>` (replaced by `/finsocnet:card`). `/finsocnet:skills` changes meaning: the v1 "System vs Improved Strategy skills" split is gone; it now lists core vs installed skills.

---

## 4. Documentation to Update in Phase 8

- `AGENTS.md`: rewrite from this spec (skill table = SPEC §5, pipelines = 03, sessions = 04). Remove Chroma, `hypothesis-miner`, `user-skill-synthesizer`, password login, `vector-search`/`rag-search`.
- `README.md`: product overview, install, quickstart (explore → search).
- `.env.example`: 00 §6.
- Each SKILL.md: 00 §9 template.

---

## 5. Skill Installer (`skill-installer`)

Lets the user paste a link to any agentskills.io skill and get it installed into `skills/` after validation, a security review by the agent, and the user's yes. Procedures and review rules for the agent: `skills/skill-installer/SKILL.md` and its `references/` (`review_checklist.md` §1 is the source of truth for scanner rules; implement every rule in it).

### 5.1 Code

| Path | Content |
|---|---|
| `fsh/core/skill_install.py` | `resolve(link)`, `fetch(link, skill)`, `safe_extract()`, `scan(staging)`, `validate_frontmatter()`, `verify_review()`, `install()`, `remove()`, lock read/write |
| `skills/skill-installer/scripts/skill_installer.py` | thin CLI: `resolve, fetch, check, diff, install, list, outdated, remove, discard` (standard envelope, exit codes 00 §3.3) |
| `fsh/skills.py` | replace `SYSTEM_SKILL_NAMES` with: core = every folder in `skills/` not in the lock; installed = lock entries, also one that still lies at the old place `.agents/skills/<name>` |

### 5.2 Fetching (never executes anything)

- GitHub: `GET /repos/<o>/<r>/commits/<ref>` → commit SHA; tree via `GET /repos/<o>/<r>/git/trees/<sha>?recursive=1`; files via `https://codeload.github.com/<o>/<r>/tar.gz/<sha>` streamed and filtered to the chosen path. No token is sent: 60 requests an hour.
- Other git: refused. `git clone` asks no robots.txt and keeps no limit (04 §7), so the user clones, and the folder is copied into staging without its `.git`.
- Archives: Python `zipfile`/`tarfile` with manual member checks before writing (reject links, absolute paths, `..`, device files; enforce B4 limits while streaming). Never `extractall` without filters.
- Web pages: through `web-reader`; only links are returned.
- Staging layout: `data/skill-staging/<staging_id>/{skill/, manifest.json, check.json, review.json}`. `staging_id` = `st-<UTC yyyymmddHHMMSS>-<4 hex>`. Staging folders older than 7 days are deleted by `fetch` and `list`.
- `manifest.json`: `{staging_id, source:{kind, url, repo, ref, commit, path}, fetched_at, files:{<relpath>:{sha256, bytes, type}}}`.

### 5.3 Check

1. Block rules B1–B6, then high H1–H8, medium M1–M4, info. B6 and H6 know the skills of fsh in `skills/` and in `.agents/skills/`; a folder `skills/` counts only with a name of fsh before or behind it, because many a skill has one (`SKL-6`). Each finding: `{id: "F<n>", rule, severity, file, line, excerpt}`; excerpts ≤ 200 chars with anything that looks like a secret masked.
2. `files_to_read`: every text file with its sha256; on updates, unchanged files (same hash as the lock) are marked `unchanged: true`.
3. Output also has `frontmatter`, `dependencies` (PEP 723 blocks, imports not in `pyproject.toml`, other manifests), `hosts`, and `conflict`.
4. `--as <new-name>`: validation runs as if the folder and frontmatter `name` were renamed; `install --as` rewrites only the frontmatter `name` line and records `renamed_from` in the lock.

### 5.4 Install

`install` verifies, in order: staging exists and has no block finding → `review.json` validates against `fsh/core/schemas/skill_review.schema.json` → every manifest file is in `files_read` with the same sha256 and the staged file still has that hash → every high finding has `assessment` ∈ {`false_positive`, `accepted`} → `verdict = approve` → `--user-confirmed` present → target name free (or `--replace` and the existing entry is an installed skill from the same source). Then: copy to `skills/<name>.tmp-<4hex>/`, rename into place (atomic), back up any replaced folder to `data/skill-backups/<name>-<UTC>/`, write the lock, record the run, delete staging. Dependencies are never installed; they are reported.

### 5.5 Lock file `config/skills.lock.json` (git-tracked)

```json
{
  "version": 1,
  "skills": {
    "pdf-tools": {
      "source": {"kind": "github", "url": "https://github.com/o/r/tree/main/skills/pdf-tools",
                 "repo": "o/r", "ref": "main", "commit": "3f2a1bc…(40 hex)", "path": "skills/pdf-tools"},
      "installed_at": "2026-10-28T09:15:00Z",
      "run_id": 42,
      "renamed_from": null,
      "files": {"SKILL.md": "<sha256>", "scripts/extract.py": "<sha256>"},
      "review": {"verdict": "approve", "high_accepted": ["H1: uvx markitdown for DOCX"],
                 "summary": "Extracts text and tables from PDFs with pypdf. No network.",
                 "reviewed_by": {"harness": "claude-code", "model": "…"}},
      "dependencies": ["pypdf (PEP 723)"]
    }
  }
}
```

`outdated` compares `source.commit` with the current commit of `source.ref` (no download) and the installed files with `files` hashes (`locally_modified`). `kind = local` entries have no upstream check.

### 5.6 Tests

Offline fixtures in `tests/fixtures/skill-installer/`: a clean skill; one per block rule (symlink, `../` zip entry, ELF file, oversize, bad name, core-name collision); one per high rule; a skill whose SKILL.md hides a zero-width-character instruction; a repo with three skills; a `review.json` missing one file; a staged file modified after `check` (must fail with `REVIEW_INCOMPLETE`). Assert that no test ever executes a staged file (patch `subprocess` to fail on any staged path).

