"""LCK-R2: two stores that differ only in the words of texts, not in how many, give an agent the same bytes for every reading command and every guess, in a
process of its own and through the helper process. What each command says without a guess, and the commands that write: `test_text_lock.py`."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any, Iterator

import pytest
from hypothesis import strategies as st

from fsh import daemon as client
from fsh.core import content, embed
from fsh.core.db import connect, settle
from fsh.run import reads, run
from logic.every import every
from tests import stores
from tests.integration.daemon_home import Home
from tests.integration.test_text_lock import OPEN, READ, TIMES, WHO, WORDS, Asked, word

LONG = " ".join(f"{{}}word{n}" for n in range(90))  # more than 500 characters: from there on a copy is known as one


class Store(Home):
    """One of the two, in a home folder of its own, with a vector for each text, each quote and each card, and with its helper process."""

    def __init__(self, conn: Any, stem: str) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="fsh-d-", dir="/tmp"))
        self.home, self.db = str(self.folder / "home"), str(self.folder / "home/knowledge.db")
        rid = conn.execute("SELECT MAX(id) FROM agent_runs").fetchone()[0]
        content.add_content(conn, {"id": "web:long", "platform": "web", "content_type": "article", "title": "A long note", "fetch_method": "web", "language": "en",
                                   "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": LONG.replace("{}", stem)}]}, rid)
        settle(conn)
        stores.copy_to(conn, self.db)
        self.name = str(stores.database(self.db)) if stores.POSTGRES else self.db
        self.server = client.server_of(self.name)
        assert run(["embed", "sync", "--kinds", ",".join(embed.KINDS), "--run", str(rid)], self.ctx(db=self.db, caller="person")).code == 0
        with connect(self.db) as mine:  # as in a store with many texts
            mine.execute("INSERT INTO common_words (word, segments, upto_id, counted_at) VALUES (?, 1, 1, '2026-12-02T00:00:00Z')", (f"{stem}22q",))

    def says(self, argv: list[str], helper: bool, caller: str = "agent") -> tuple[int, str] | None:
        said = self.ask(argv, caller=caller) if helper else run(argv, self.ctx(db=self.db, caller=caller))._asdict()
        if said is None or "code" not in said:  # busy: then the command answers by itself
            return None
        text = (said["out"] + said["err"]).replace(str(self.folder), "").replace(self.name, "<store>")
        return said["code"], TIMES.sub("", re.sub(r"ft_\d+_[0-9a-f]+_\d+", "", text))


@pytest.fixture(scope="module")
def two() -> Iterator[tuple[Store, Store]]:
    with pytest.MonkeyPatch.context() as m, tempfile.TemporaryDirectory(prefix="fsh-two-") as folder:
        m.setenv("FSH_EMBED_PROVIDER", "hashing")
        made: list[Store] = []
        try:
            for w, stem in zip(Asked(Path(folder)).worlds, ("plant", "crown")):
                made.append(Store(w.db, stem))
                made[-1].up()
            yield made[0], made[1]
        finally:
            for s in made:
                s.close()


WHERE = [("content_segments", "text"), ("segment_translations", "text_en"), ("card_citations", "quote"), ("contents", "title"), ("contents", "author_handle"), ("persons", "bio"), ("person_skills", "content_markdown"), ("sources", "title")]
SOME = [w for spot in WHERE if spot in WORDS for w in (word(*spot), word(*spot).replace("plant", "crown"))]
GUESSES = [*SOME, *SOME, "plant*", "crown*", "plantword7", "crownword7", "rates", "bonds", "breakout", "open words", "the", "nothing like it"]
EXPRESSIONS = ['quotes : "{}"', "{{quotes}} : {}", "{{quotes claim}} : {}", "-claim : {}", "{}", "rates OR {}", "rates NOT {}", "rates AND {}", "NEAR({} rates)", "^{}", "quotes:{}", '"quotes" : {}', "({}) OR (quotes : ({}))"]


def card(**words: Any) -> str:
    """A question as an agent asks it: the file `--query-card` reads."""
    return json.dumps({"intent": "find_rules", "question": "What do they do?", "subject": "rates", "terms": ["breakout"], **words})


COMMANDS = {
    "search": lambda g, e: ["search", g], "words": lambda g, e: ["search", g, "--mode", "lexical"], "meaning": lambda g, e: ["search", g, "--mode", "semantic"], "both": lambda g, e: ["search", g, "--mode", "hybrid"],
    "texts": lambda g, e: ["search", g, "--types", "contents"], "people": lambda g, e: ["search", g, "--types", "persons,skills"], "cards": lambda g, e: ["card", "search", "--text", g],
    "cards by meaning": lambda g, e: ["card", "search", "--mode", "semantic", "--text", g], "a query card": lambda g, e: ["card", "search", "--query-card", card(aliases=[g], fts_queries=[e])],
    "its subject": lambda g, e: ["card", "search", "--query-card", card(subject=g)], "the whole search": lambda g, e: ["search", "--query-card", card(aliases=[g], fts_queries=[e])],
    "in a text": lambda g, e: ["content", "search", g], "in this text": lambda g, e: ["content", "search", g, "--content", READ], "titles": lambda g, e: ["content", "list", "--search", g],
    "the vectors": lambda g, e: ["embed", "query", "--text", g], "of texts": lambda g, e: ["embed", "query", "--text", g, "--kinds", "segment"], "of people": lambda g, e: ["embed", "query", "--text", g, "--kinds", "card,person,skill"], "of quotes": lambda g, e: ["embed", "query", "--text", g, "--kinds", "card,segment"],
    "a name": lambda g, e: ["person", "candidates", "--name", g], "a word of the list": lambda g, e: ["vocab", "lookup", g], "in SQL": lambda g, e: ["query", "--sql", f"SELECT count(*) AS n FROM card_citations WHERE quote LIKE '%{g.replace(chr(39), '')}%'"],
    "the common words": lambda g, e: ["query", "--sql", "SELECT word FROM common_words"], "the quote": lambda g, e: ["card", "get", "2", "--citations", "--why"], "the neighbours": lambda g, e: ["graph", f"content:{READ}", "--depth", "2"], "the person": lambda g, e: ["person", "get", WHO],
    "the questions": lambda g, e: ["review", "list", "--type=person"], "about somebody": lambda g, e: ["review", "list", "--type=person", "--person", WHO],
}


def put(argv: list[str], store: Store) -> list[str]:
    """A question that a command reads from a file lies in the folder of each store."""
    out = []
    for a in argv:
        if a.startswith("{"):
            (store.folder / "q.json").write_text(a, encoding="utf-8")
            a = "q.json"
        out.append(a)
    return out


FIRST = [(name, g, e) for name in COMMANDS for g, e in ((word("content_segments", "text"), EXPRESSIONS[0]), (word("card_citations", "quote"), EXPRESSIONS[1]))]


def test_lck_r2_any_command_and_any_guess_alone_and_through_the_helper(two):
    @every(st.tuples(st.sampled_from(sorted(COMMANDS)), st.lists(st.sampled_from(GUESSES), min_size=1, max_size=3).map(" ".join), st.sampled_from(EXPRESSIONS)), *FIRST, at_once=1, steps=8)
    def check(name, guess, expression):
        argv = COMMANDS[name](guess, expression.replace("{}", guess).replace("{{", "{").replace("}}", "}"))
        for helper in (False, True):
            one, other = (s.says(put(argv, s), helper) for s in two)
            assert one is None or other is None or one == other, f"LCK-R2: {'through the helper' if helper else 'alone'}: {argv}: {one} and {other}"
    check()


def test_lck_r2_the_pair_is_one_that_a_person_tells_apart(two):
    """Else the test above would hold for a store without words. And the helper process answers these commands, it does not send them back."""
    seen, answered = set(), 0
    for name, make in COMMANDS.items():
        guess = word(*(("card_citations", "quote") if name == "in SQL" else ("content_segments", "text")))
        argv = make(guess, f"quotes : {word('card_citations', 'quote')}")
        assert reads(argv), name
        for helper in (False, True):
            one, other = (s.says(put(argv, s), helper, "person") for s in two)
            answered += helper and one is not None
            seen |= {name} if one != other else set()
    assert answered > len(COMMANDS) // 2, answered
    assert {"search", "texts", "in a text", "in this text", "a query card", "of texts", "of people", "in SQL", "the quote", "people", "the common words"} <= seen, sorted(COMMANDS.keys() - seen)


def test_lck_r2_only_a_whole_text_is_known_as_a_copy(two):
    """Whoever brings a text of 500 characters has it. With a word less or another one nothing says that it is nearly there."""
    whole = LONG.replace("{}", "plant")
    for text, known in ((whole, True), (whole.rsplit(" ", 1)[0], False), (whole.replace("plantword7 ", "plantword8 ", 1), False), (whole.replace("plant", "crown", 1), False)):
        said = []
        for s in two:
            record = {"id": f"web:mine{abs(hash(text))}", "platform": "web", "content_type": "article", "fetch_method": "web", "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": text}]}
            (s.folder / "r.json").write_text(json.dumps(record), encoding="utf-8")
            code, out = s.says(["content", "add", "--run", "1", "--file", "r.json"], False) or (1, "")
            assert code == 0, out
            said.append(json.loads(re.sub(r'"elapsed_ms":\s*,?', "", out).replace('"meta":{}', '"meta":0').replace(":,", ":0,").replace(":}", ":0}"))["data"]["duplicate_of"])
        assert said == (["web:long", None] if known else [None, None]), f"LCK-R2: {text[-40:]}: {said}"
    assert OPEN != READ
