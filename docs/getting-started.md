# Getting started

## Requirements

`uv`, Python ≥ 3.12, SQLite ≥ 3.38 (part of Python). Optional: a [PostgreSQL server](configuration.md#postgresql) instead of the SQLite file, and the Firefox of fsh for sites that need your login, 0.3 GB, loaded by `fsh browser install` ([Sessions](sessions.md), Linux only). About 0.1 GB of disk for the embedding model.

## Install

[INSTALL.md](../INSTALL.md) has every step, also for an upgrade and for removing fsh, and a text for your agent. In short, from a checkout:

```bash
git clone https://github.com/lazyquant-org/fsh && cd fsh
./install.sh                      # the command and the harness registration
# or by hand
uv sync
uv run fsh kb init          # creates the database (~/.lazyquant/db/fsh.db; one from before stays in use), applies the migrations, loads the vocabulary seed
uv run fsh install all      # slash commands and skill links for every harness it finds (Claude Code, OMP, Pi, Hermes, Codex, OpenClaw)
```

`fsh kb doctor` must print `"ok": true`, and `fsh home` says where your data is and why ([Configuration](configuration.md#home-folder)).

Without a checkout: `uv tool install "fsh @ git+https://github.com/lazyquant-org/fsh"`. Migrations, settings and skills are part of the package.

### Two extras

| Extra | What for | In a checkout | The command alone |
|---|---|---|---|
| `audio` | speech to text, for recordings without a transcript | `uv sync --extra audio` | `uv tool install --reinstall-package fsh "fsh[audio] @ git+https://github.com/lazyquant-org/fsh"` |
| `ocr` | scanned pages in PDF files | `uv sync --extra ocr` | the same with `fsh[ocr]` |

Everything else works without them. `./install.sh` and the Docker image come without them, and a plain `uv sync` takes them out again.

**What they bring besides Python code**, as read in the packages on 2026-12-27. It matters to whoever passes on an environment or an image that holds them; fsh gives no legal advice.

- `audio` installs `av` (BSD-3-Clause; 19.0.2). Its ready-made package holds FFmpeg (LGPL 3 or later) with `libx264` and `libx265`, which are under the GPL, version 2 or later.
- `ocr` installs `ocrmypdf` and `pikepdf` (MPL 2.0), `fpdf2` and `img2pdf` (LGPL 3). It calls programs that fsh does not install and you bring yourself: Tesseract (Apache 2.0) and Ghostscript (AGPL), and, where you have them, `unpaper`, `pngquant`, `jbig2enc` and veraPDF.
- An install without extras holds no package under the AGPL, and none that comes under the GPL alone: `tld` lets you choose between MPL 1.1, GPL 2 and LGPL 2.1; `certifi` and `tqdm` are under the MPL 2.0. `numpy` holds a part of the GCC runtime, under the GPL with the exception for programs that use it.

**Coming from the old name:** run `./install.sh` again in your checkout, or `uv sync --reinstall-package fsh` after `git pull`. Your `data/` stays in use, and `finsocnet` starts the same program until 2027-06-30. To keep the data outside the checkout: `fsh home move --to <folder>`.

## First run: one podcast episode, end to end

Every workflow starts with a **run** (an audit record) and passes it to every write.

```bash
R=$(uv run fsh kb run start --skill market-idea-miner --goal "mine one episode" --harness claude-code --model <model> | jq -r .data.run_id)

# 1. fetch and store (any platform skill; --ingest stores it)
uv run skills/podcast-explorer/scripts/podcast.py fetch "<feed address>#<episode id>" --ingest --run $R

# 2. tell the system what language it is (agent: skill translator) and mine it (agent: skill market-idea-miner)
#    -> Knowledge Cards written as JSON, validated, deduplicated, committed
uv run fsh kb card validate --file cards.json
uv run fsh kb card candidates --file cards.json
uv run fsh kb card commit --file decisions.json --run $R

# 3. make it searchable by meaning and ask
uv run fsh kb embed sync
uv run fsh search "when should I take profits on a breakout?" --ui

uv run fsh kb run end --run $R --outcome success --stats '{"cards": 5}'
```

In a harness you do not type these: `/finsocnet:mine <url>`, `/finsocnet:search <question>`, `/finsocnet:strategy <person>`, `/finsocnet:explore <seed>`. The skills carry the procedures.

## Explore on your own

```bash
uv run fsh explore add "pairs trading"                    # any topic, URL, @handle, person or query
uv run fsh explore add https://quant.stackexchange.com/questions/tagged/risk-management
# in the harness: /finsocnet:explore-step   (one step; /loop 30m /finsocnet:explore-step to keep going)
```

## Look at it

```bash
uv run fsh kb stats --ui
uv run fsh dashboard           # in your browser: open the link that it prints
```

Next: [Dashboard](dashboard.md), [Concepts](concepts.md).
