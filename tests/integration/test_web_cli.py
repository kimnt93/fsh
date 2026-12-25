"""What the web page hands to `fsh` (`web/src/lib/cli.ts`): no value of a request becomes an option or another command, and the open route is gone."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from fsh import cli
from fsh.commands import TABLE
from fsh.core.output import CliError
from fsh.run import _parse, reads

WEB = Path(__file__).resolve().parents[2] / "web/src"
BAD = ["--ui", "--db=/tmp/other.db", "--db", "--help", "-h", "--format", "--", "-", "--limit=1", "; init", "$(init)", "init", "ends\nwith two lines"]
# every function of the file that takes something from a request, with the bad value in each place
CALLS = """
import(process.argv[1]).then(async (cli) => {
  for (const v of JSON.parse(process.argv[2])) {
    const all = [
      () => cli.getCards({ search: v }), () => cli.getCards({ person: v, category: v, status: v, kind: v, domain: v, evidence: v, newest: true }), () => cli.getCard(v), () => cli.getTaxonomy(v),
      () => cli.getPerson(v), () => cli.getPersonCards(v, v), () => cli.getPersonRulebook(v), () => cli.getSources({ platform: v, person: v, status: v, kind: v, medium: v }), () => cli.getSource(v),
      () => cli.getContentList({ platform: v, status: v, person: v, source: v, type: v, medium: v }), () => cli.getContent(v), () => cli.getContentView(v, 0, 3), () => cli.getVocab(v), () => cli.lookupVocab(v),
      () => cli.searchAll({ q: v, types: [v], mode: v, filters: { kind: v, category: v, domain: v, horizon: v, evidence_min: v, person: v, instrument: [v, v], min_persons: v, platform: [v], content_type: v, since: v, language: v, status: v } }),
    ];
    for (const call of all) await call().catch(() => 0);
  }
  await cli.getSkillDetail("../../etc").then(() => process.exit(9), () => 0);
});
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js, which reads the TypeScript as it is")
def test_no_value_of_a_request_becomes_an_option_or_another_command(tmp_path):
    (tmp_path / "pyproject.toml").touch()
    fake = tmp_path / ".venv/bin/fsh"
    fake.parent.mkdir(parents=True)
    fake.write_text("#!/usr/bin/env python3\nimport json, sys\nopen('said', 'a').write(json.dumps(sys.argv[1:]) + '\\n')\nprint('{\"ok\": true, \"data\": {}}')\n")
    fake.chmod(0o755)
    (tmp_path / "cli.ts").write_bytes((WEB / "lib/cli.ts").read_bytes())
    p = subprocess.run(["node", "-e", CALLS, str(tmp_path / "cli.ts"), json.dumps(BAD)], capture_output=True, text=True, cwd=tmp_path, timeout=100)
    if "ERR_UNKNOWN_FILE_EXTENSION" in p.stderr:
        pytest.skip("this Node.js reads no TypeScript")
    assert p.returncode == 0, p.stderr
    said = [json.loads(line) for line in (tmp_path / "said").read_text().splitlines()]
    assert len(said) > 10 * len(BAD)
    for argv in said:
        if argv == ["home"]:
            continue
        assert not {"--ui", "--db", "--help", "-h"} & set(argv) and not any(a.startswith("--db") for a in argv), argv  # what `cli.py` looks for before it parses
        if argv[0] == "strategy":
            assert argv[1] == "--" and len(argv) == 3 and not argv[2].startswith("-")
            continue
        assert argv[0] == "kb" and argv[1] in TABLE and reads(argv), argv
        assert cli._with_full_db(argv) == argv
        try:
            args = _parse(argv, 80)
        except CliError as e:
            assert "invalid" in e.message, (argv, e.message)  # the value is none of the choices; never an unknown or a missing option
            continue
        assert args.db is None and args.format == "json" and args.words[0] == argv[1] and set(args.words) <= set(argv[1:3]), argv


def test_the_open_route_is_gone():
    assert not (WEB / "app/api/cli").exists() and not (WEB / "app/cli").exists()
    text = "".join(f.read_text(encoding="utf-8") for f in WEB.rglob("*.ts*"))
    assert "/api/cli" not in text and "SERVE_URL" not in text and '"/cli"' not in text and "next/font" not in text
    assert "runCliCommand" not in "".join(f.read_text(encoding="utf-8") for f in (WEB / "app").rglob("*.ts*"))
