"""`bench/cli_speed.py`: which targets it holds, and that it says so when one is missed or nothing can be measured."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parents[2] / "bench/cli_speed.py"
spec = importlib.util.spec_from_file_location("cli_speed", FILE)
assert spec and spec.loader
speed = importlib.util.module_from_spec(spec)
sys.modules["cli_speed"] = speed
spec.loader.exec_module(speed)


def program(folder: Path, name: str, body: str) -> str:
    folder.mkdir(exist_ok=True)
    f = folder / name
    f.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    f.chmod(0o755)
    return str(f)


@pytest.fixture
def fast(tmp_path) -> str:
    return program(tmp_path / "bin", "fsh", 'echo \'{"data": {}}\'\n')


def test_the_targets_are_those_of_the_package():
    fixed = {name: line.limit_ms for check in ("help", "cold") for name, line in speed.CHECKS[check].items()}
    assert fixed == {"help": 60, "card": 120, "person": 120, "word search": 120} and speed.BESIDE == 1.35
    assert [line.times_python for line in speed.CHECKS["ci"].values()] == [7]
    assert {name: line.limit_ms for name, line in speed.CHECKS["warm"].items()} == {"warm card": 40, "warm person": 40, "warm search by meaning": 50}
    assert {name: line.limit_ms for name, line in speed.CHECKS["first"].items()} == {"first search by meaning": 800}


def lines(**ms: float) -> dict[str, list[float]]:
    return {name.replace("_", " "): [1.0, value, 9999.0] for name, value in ms.items()}  # the median counts, not the best or the worst


@pytest.mark.parametrize("check, took, beside, met", [
    ("help", lines(help=60.0), False, True), ("help", lines(help=60.1), False, False),
    ("cold", lines(card=120.0, person=119.0, word_search=1.0), False, True), ("cold", lines(card=1.0, person=1.0, word_search=120.1), False, False),
    ("cold", lines(card=135.0, person=135.0, word_search=135.0, hph_card=100.0), True, True), ("cold", lines(card=135.1, person=1.0, word_search=1.0, hph_card=100.0), True, False),
    ("ci", {"card beside python": [70.0], "python alone": [10.0]}, False, True), ("ci", {"card beside python": [70.1], "python alone": [10.0]}, True, False)])
def test_a_target_is_met_up_to_its_limit(check, took, beside, met, capsys):
    assert speed.report(speed.CHECKS[check], took, beside) is met
    assert ("MISSED" in capsys.readouterr().out) is not met


def test_a_missed_target_ends_with_1(tmp_path, fast, capsys):
    assert speed.main(["--check", "help,cold", "--rounds", "1", "--fsh", fast]) == 0
    out = capsys.readouterr().out
    assert "1 rounds" in out and "load" in out and "every target is met" in out
    slow = program(tmp_path / "slow", "fsh", 'if [ "$1" = --help ]; then sleep 0.2; fi; echo \'{"data": {}}\'\n')
    assert speed.main(["--check", "help", "--rounds", "1", "--fsh", slow]) == 1
    assert "a target is missed" in capsys.readouterr().out


def test_the_invented_home_is_written_by_the_real_commands(tmp_path):
    """Whoever starts it: an agent, as in CI, may not write a card, and then nothing could be measured."""
    fsh = str(Path(sys.executable).parent / "fsh")
    env = speed.invented_home(fsh, str(tmp_path))
    assert b"sell a third of a breakout after 0 days" in speed.answer([fsh, *speed.CARD], env, str(tmp_path))
    assert b"Example Trader 1" in speed.answer([fsh, "kb", "person", "get", speed.PERSON], env, str(tmp_path))
    assert b"sell a third" in speed.answer([fsh, "kb", "search", "breakout"], env, str(tmp_path))


@pytest.mark.parametrize("said, code", [("every one", 0), ("not one", 2)])
def test_a_warm_time_counts_only_when_the_helper_process_has_answered(said, code, tmp_path, capfd):
    """A command that ran without the helper would be a wrong time, not a slow one."""
    count = 'echo x >> "$HOME/asked"' if said == "every one" else ":"
    fake = program(tmp_path / "helped", "fsh", f"""mkdir -p "$FSH_HOME"
if [ "$1 $2" = "daemon status" ]; then echo "{{\\"data\\": {{\\"answered\\": $(cat "$HOME/asked" 2>/dev/null | wc -l), \\"models\\": [{{\\"ready\\": true}}]}}}}"; exit; fi
if [ -z "$FSH_NO_DAEMON" ]; then {count}; fi
echo '{{"data": {{}}, "mode":"hybrid"}}'
""")
    (tmp_path / "models/one").mkdir(parents=True)
    (tmp_path / "models/one/model.onnx").touch()
    assert speed.main(["--check", "warm,first", "--rounds", "2", "--fsh", fake, "--models", str(tmp_path / "models")]) == code
    out, err = capfd.readouterr()
    assert ("answered 0 of 12 warm commands" in err) is (code == 2) and ("warm search by meaning" in out) is (code == 0)
    assert speed.main(["--check", "first", "--rounds", "1", "--fsh", fake, "--models", str(tmp_path / "none")]) == 2 and "no model is stored" in capfd.readouterr().err


def test_without_hph_or_fsh_it_says_so(tmp_path, fast, monkeypatch, capsys):
    monkeypatch.setenv("PATH", "/nonexistent")
    assert speed.main(["--check", "help", "--beside", "hph", "--fsh", fast]) == 2 and "hph is not installed" in capsys.readouterr().err
    assert speed.main(["--fsh", str(tmp_path / "nosuch")]) == 2 and "uv sync" in capsys.readouterr().err
    assert speed.main(["--fsh", program(tmp_path / "broken", "fsh", "exit 3\n")]) == 2 and "exit code 3" in capsys.readouterr().err
    with pytest.raises(SystemExit) as e:
        speed.main(["--check", "nosuch"])
    assert e.value.code == 2


def test_hph_only_reads_without_its_helper_and_nothing_of_it_is_printed(tmp_path, fast, monkeypatch, capfd):
    log = tmp_path / "log"
    hph = program(tmp_path / "other", "hph", f'echo "$HPH_NO_DAEMON $*" >> {log}\necho \'{{"rows": [{{"id": "H-7", "title": "private"}}]}}\'\n')
    monkeypatch.setenv("PATH", str(Path(hph).parent) + ":/usr/bin:/bin")
    speed.main(["--check", "help,cold", "--beside", "hph", "--rounds", "1", "--fsh", fast])
    assert set(log.read_text().splitlines()) == {"1 list --json", "1 --help", "1 show H-7 --json"}
    out = capfd.readouterr()
    assert "private" not in out.out + out.err and "H-7" not in out.out + out.err and "hph card" in out.out
