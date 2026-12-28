#!/usr/bin/env python3
"""Takes docs/assets/dashboard-*.png: the real page of `fsh dashboard` on a small invented store. Nobody and nothing in it is real.

    python docs/assets/build_dashboard.py        needs Docker (the pinned Playwright image) and `npm --prefix web ci --ignore-scripts`
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from fsh.commands import dashboard  # noqa: E402
from fsh.core import contradictions, migrations  # noqa: E402
from fsh.core.db import connect  # noqa: E402
from fsh.core.runs import end_run, start_run  # noqa: E402
from fsh.run import Ctx  # noqa: E402
from tests.dashboard.store import row  # noqa: E402

PEOPLE = [("mira-solane", "Mira Solane", "trader", "Harbor Lane Capital"), ("teo-varga", "Teo Varga", "trader", None), ("ilka-brandt", "Ilka Brandt", "portfolio_manager", "Northmoor Partners"),
          ("sunil-okafor", "Sunil Okafor", "academic", "Eastmere University"), ("greta-lindqvist", "Greta Lindqvist", "economist", None), ("paolo-renner", "Paolo Renner", "author", None)]
# kind, category, subject, claim, then who says it: a person, the day, how it was shown, the words; "-" before a person: against it
CARDS = [
    ("rule", "trade_management", "Taking a first profit after a breakout", "IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position",
     [("mira-solane", "2026-11-18", "audited", "After a breakout I sell a quarter to a third on day three to five."), ("teo-varga", "2026-10-02", "backtested", "The first piece of a breakout goes out within the first week."),
      ("-ilka-brandt", "2026-09-14", "claimed", "Selling a breakout early is how you miss the one trade that pays for the year.")]),
    ("rule", "entry_and_execution", "Volume on the day of a breakout", "IF breakout AND volume above 1.5 times its 50-day average THEN ENTER_LONG",
     [("mira-solane", "2026-11-18", "backtested", "A breakout without volume is a rumor. I want one and a half times the average."), ("paolo-renner", "2026-08-21", "claimed", "Volume is what makes a breakout real.")]),
    ("observation", "market_dynamics", "Breakouts in a weak market", "breakouts fail more often while the index is below its 200-day average",
     [("sunil-okafor", "2026-07-09", "backtested", "Failure rates of breakouts nearly double below the 200-day average of the index."), ("greta-lindqvist", "2026-10-27", "claimed", "In a falling market a breakout is mostly a trap.")]),
    ("rule", "risk_and_sizing", "Stop under the base of a breakout", "IF breakout position THEN stop below the low of the base", [("teo-varga", "2026-10-02", "audited", "My stop on a breakout sits under the base, never inside it.")]),
    ("rule", "trade_management", "Holding a whole breakout position", "IF breakout position THEN HOLD whole position until close below the 50-day average",
     [("ilka-brandt", "2026-09-14", "backtested", "I hold the whole breakout until it closes under the fifty-day line.")]),
    ("practice", "psychology_and_review", "Smaller size after a losing streak", "IF 4 losses in a row THEN halve the size until 2 wins", [("mira-solane", "2026-06-30", "audited", "Four losses in a row and I cut my size in half."), ("paolo-renner", "2026-08-21", "claimed", "Trade small when you trade badly.")]),
    ("mechanism", "market_dynamics", "Why small caps lag when rates rise", "higher short rates raise the interest cost of small caps first", [("greta-lindqvist", "2026-10-27", "claimed", "Small firms borrow short, so they feel a rate rise first.")]),
]
STEPS = """
import { chromium } from "/work/node_modules/@playwright/test/index.mjs";
const { at, key } = JSON.parse(process.env.PAGE);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 860 }, locale: "en-US", timezoneId: "UTC" });
await page.addInitScript((own) => localStorage.setItem("fsh-key", own), key);
for (const [name, path] of [["overview", "/"], ["search", "/search?q=breakout"], ["card", "/card/1"]]) {
  await page.goto(at + path);
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `/pictures/dashboard-${name}.png` });
}
await browser.close();
"""


def build(path: Path) -> None:
    db = connect(path)
    migrations.migrate(db)
    runs = [start_run(db, skill, goal, "claude-code", "invented-model") for skill, goal in (("people-discoverer", "find who writes about breakouts"), ("market-idea-miner", "mine Second Close, episode 12"))]
    for run in runs:
        end_run(db, run, "success", {})
    for id_, name, profession, firm in PEOPLE:
        row(db, "persons", id=id_, canonical_name=name, profession=profession, affiliation=firm)
    said: dict[tuple[str, str], str] = {}
    for who, day, words in sorted({(who.lstrip("-"), day, words) for *_, quotes in CARDS for who, day, _, words in quotes}):
        if (who, day) not in said:
            cid = said[who, day] = f"web:{len(said) + 1:016x}"
            row(db, "contents", id=cid, platform="web", content_type="article", title=f"Notes of {day}", url=f"https://{who}.example/{day}", published_at=day, fetch_method="web", person_id=who)
            row(db, "person_appearances", person_id=who, content_id=cid, role="author", match_status="confirmed", evidence="the page is theirs")
        cid = said[who, day]
        row(db, "content_segments", content_id=cid, seq=db.execute("SELECT COUNT(*) FROM content_segments WHERE content_id = ?", (cid,)).fetchone()[0], kind="post", locator_json="{}", text=words)
    for n, (kind, category, subject, claim, quotes) in enumerate(CARDS, 1):
        row(db, "knowledge_cards", card_version=1, kind=kind, domain="trading_strategy", category=category, subject=subject, claim=claim, terms_json=["breakout"] if "breakout" in claim else ["risk"], evidence_level=quotes[0][2],
            transformer_version="1", produced_by="invented", run_id=runs[1])
        for who, day, level, words in quotes:
            row(db, "card_citations", card_id=n, content_id=said[who.lstrip("-"), day], segment_seq=0, person_id=who.lstrip("-"), quote=words, run_id=runs[1], said_on=day, evidence_level=level, stance="disputes" if who[0] == "-" else "supports")
    from fsh.core import cards
    cards.link_cards(db, 1, 5, "contradicts", "one sells a part, the other holds everything", runs[1])
    assert contradictions.between(db, 1, 5)
    for query, n in (("How do traders size up again after a losing streak?", 4), ("Do breakouts work in bonds?", 2)):
        row(db, "knowledge_gaps", query=query, verdict="weak_answer" if n > 2 else "no_answer", asked_count=n)
    db.commit()
    db.close()


def main() -> int:
    image = next(line.split("?=")[1].strip() for line in (ROOT / "web" / "Makefile").read_text(encoding="utf-8").splitlines() if line.startswith("PLAYWRIGHT_IMAGE"))
    with tempfile.TemporaryDirectory(prefix="fsh-pictures-") as folder:
        home, script = Path(folder, "home"), Path(folder, "steps.mjs")
        home.mkdir()
        script.write_text(STEPS, encoding="utf-8")
        os.environ.update({"HOME": folder, "FSH_HOME": str(home), "FSH_NO_DAEMON": "1"})
        build(home / "knowledge.db")
        ctx = Ctx(str(home / "knowledge.db"), str(home), folder, "hashing", "", None, False, 0, "", None, "person")
        with dashboard.Dashboard(0, ctx, dashboard.page_files(ROOT / "web" / "dist")) as server:
            threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
            page = f'{{"at": "http://{server.address}", "key": "{server.key}"}}'
            code = subprocess.run(["docker", "run", "--rm", "--init", "--ipc=host", "--network", "host", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp", "-e", f"PAGE={page}",
                                   "-v", f"{ROOT / 'web'}:/work:ro", "-v", f"{script}:/steps/steps.mjs:ro", "-v", f"{HERE}:/pictures", image, "node", "/steps/steps.mjs"], check=False).returncode
            server.shutdown()
    return code


if __name__ == "__main__":
    sys.exit(main())
