"""Who says what, who agrees and disagrees: a view of the tables, with no table of its own (docs/graph.md, specs/03-pipelines.md §4.3).

A graph starts at one node and takes its edges; with depth 2 also those of its neighbours. Every edge is worked out from its rows, the same from both ends:
what the store holds as live and settled today, read through every merge."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from itertools import chain
from typing import Any, NamedTuple

from fsh.core import contradictions, support
from fsh.core.db import dumps, loads
from fsh.core.output import CliError

AMONG = support.AMONG
# Each through a small index of its own, not through the rows: they are long, and some thousand are asked for here.
GONE = "EXISTS (SELECT 1 FROM knowledge_cards k INDEXED BY idx_cards_gone WHERE k.id = {} AND k.status <> 'active')"
PERSON = ("CASE WHEN EXISTS (SELECT 1 FROM quote_states d INDEXED BY idx_quote_states_doubt WHERE d.citation_id = c.id AND d.person_id IS NULL) "
          "THEN (SELECT s.person_id FROM quote_states s WHERE s.citation_id = c.id ORDER BY s.id DESC LIMIT 1) ELSE c.person_id END")  # whom `support` counts
MOST = 500
COUNTED = 5_000  # `total` is exact up to here; what comes on top is only said to be there (`more`)
AT_ONCE = 1_000  # so many nodes are asked about before it is looked again whether that is enough
CHANGES = 10  # the cards that a month of a timeline names
ROOTS = ("card", "person", "term", "content")
LINKS = ("related", "contradicts", "prerequisite", "example_of", "refines")
EVEN = ("related", "contradicts")  # said the other way round they are the same link

Node = tuple[str, Any]  # its type, and its id in the store: a card has a number


Edge = tuple[str, Node, Node]  # its kind, and its two ends


Quote = tuple[int, str, str | None, str, int]  # card, text, person (None: nobody, or it is not settled who speaks), day, 1 when it is against the card


class Period(NamedTuple):
    """The first and the last day that count; None is open."""

    first: str | None = None
    last: str | None = None

    @property
    def open(self) -> bool:
        return self == (None, None)

    def holds(self, day: str) -> bool:
        return (self.first is None or day >= self.first) and (self.last is None or day <= self.last)


def period(first: str | None, last: str | None, today: str) -> Period:
    first, last = (str(date.fromordinal(support.asked_day(day, today))) if day else None for day in (first, last))
    if first and last and first > last:
        raise CliError("USAGE", f"--from {first} is after --to {last}")
    return Period(first, last)


# --- the rows -------------------------------------------------------------------------------------------------------------------

def _plain(conn: sqlite3.Connection, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    cur = conn.cursor()
    cur.row_factory = None  # tuples: some thousand rows are read here
    return cur.execute(sql, args).fetchall()


class Store:
    """Reads the rows for some nodes at a time. Only active cards and live quotes."""

    def __init__(self, conn: sqlite3.Connection, when: Period = Period()) -> None:
        self.conn, self.when = conn, when
        self.within = "" if when.open else f" AND c.said_on BETWEEN '{when.first or ''}' AND '{when.last or '9999'}'"  # two days that `period` has read
        self._cards: dict[int, list[Quote]] = {}
        merged = _plain(conn, "SELECT id, merged_into FROM persons WHERE merged_into IS NOT NULL")
        self.lead = support.leads(conn, "persons", [i for i, _ in merged])
        self.family: dict[str, list[str]] = defaultdict(list)
        for i, top in self.lead.items():
            self.family[top].append(i)

    def rows(self, sql: str, ids: Iterable[Any]) -> list[tuple[Any, ...]]:
        return _plain(self.conn, sql, dumps(sorted(ids)))

    def quotes_of(self, cards: Iterable[int]) -> list[Quote]:
        """Of these cards; each card is read once."""
        cards = set(cards)
        if new := cards - self._cards.keys():
            self._cards |= {card: [] for card in new}
            for quote in self.quotes("card_id", new):
                self._cards[quote[0]].append(quote)
        return [quote for card in cards for quote in self._cards[card]]

    def quotes(self, column: str, ids: Iterable[Any]) -> list[Quote]:
        """`column`: `card_id`, `content_id` or `person_id`, as the quote itself names them."""
        got = self.rows(f"SELECT c.card_id, c.content_id, {PERSON}, c.said_on, c.stance = 'disputes' FROM card_citations c "
                        f"WHERE c.{column} {AMONG} AND c.withdrawn_at IS NULL{self.within} AND NOT {GONE.format('c.card_id')}", ids)
        lead = self.lead
        return [(card, content, lead.get(person, person), said, against) for card, content, person, said, against in got] if lead else got

    def spoken(self, cards: Iterable[int]) -> dict[int, tuple[str, int]]:
        """Of each card, the first day and the number of its quotes, for or against."""
        return {card: (day, n) for card, day, n in self.rows(
            f"SELECT c.card_id, MIN(c.said_on), COUNT(*) FROM card_citations c WHERE c.card_id {AMONG} AND c.withdrawn_at IS NULL{self.within} AND NOT {GONE.format('c.card_id')} GROUP BY c.card_id", cards)}

    def links(self, cards: set[int]) -> list[tuple[int, int, str, str]]:
        """Those that begin or end at one of the cards, both ends active."""
        out: list[tuple[int, int, str, str]] = []
        for near, far in (("from_card", "to_card"), ("to_card", "from_card")):
            out += [l for l in self.rows(f"SELECT l.from_card, l.to_card, l.relation, substr(l.created_at, 1, 10) FROM card_links l WHERE l.{near} {AMONG} AND NOT {GONE.format('l.from_card')} AND NOT {GONE.format('l.to_card')}", cards)
                    if near == "from_card" or l[0] not in cards]
        return out

    def contradictions(self, cards: Iterable[int], both: bool = False) -> list[tuple[int, int]]:
        """The open ones with one of these cards on a side, or `both`: the two cards that they are about now, after all merges."""
        family = step = set(cards)
        while step := {r[0] for r in self.rows(f"SELECT id FROM knowledge_cards WHERE merged_into {AMONG}", step)} - family:
            family = family | step
        sides = ("card_a",) if both else ("card_a", "card_b")
        near = {pair for side in sides for pair in self.rows(f"SELECT x.id, x.card_a, x.card_b FROM contradictions x WHERE x.{side} {AMONG}", family) if not both or pair[2] in family}
        opened = {r[0] for r in self.rows(f"SELECT x.id FROM contradictions x CROSS JOIN contradiction_moves m ON m.id = {contradictions.LAST} WHERE x.id {AMONG} AND m.state = 'open'", {i for i, *_ in near})}
        pairs = [(a, b) for i, a, b in sorted(near) if i in opened]
        gone = {r[0] for r in self.rows(f"SELECT id FROM knowledge_cards INDEXED BY idx_cards_gone WHERE status <> 'active' AND id {AMONG}", {card for pair in pairs for card in pair})}
        lead = support.leads(self.conn, "knowledge_cards", gone) if gone else {}
        return [(one, two) for a, b in pairs if (one := lead.get(a, a)) != (two := lead.get(b, b))]

    def cards_by_quotes(self, term: str) -> list[tuple[int, int]]:
        """The cards that the word index finds for a term, with the number of their quotes, most quotes first, then the lower number."""
        return _plain(self.conn, f"SELECT id, n FROM (SELECT f.rowid AS id, (SELECT COUNT(*) FROM card_citations c WHERE c.card_id = f.rowid AND c.withdrawn_at IS NULL{self.within}) AS n "
                      f"FROM knowledge_cards_fts f WHERE f.knowledge_cards_fts MATCH ? AND NOT {GONE.format('f.rowid')}) WHERE n > 0 ORDER BY n DESC, id", f'terms : "{term}"')

    def with_term(self, term: str, cards: list[int]) -> list[int]:
        """Those that carry this very term, in the same order: the word index also finds a longer or a bent word."""
        there = {r[0] for r in _plain(self.conn, f"SELECT id FROM knowledge_cards WHERE id {AMONG} AND instr(terms_json, ?) > 0", dumps(sorted(cards)), f'"{term}"')}
        return [card for card in cards if card in there]

    def cards_of(self, terms: Iterable[str]) -> dict[str, list[int]]:
        """The word index finds the cards, the list of the card decides: the index also finds a longer or a bent word."""
        out = {}
        for term in terms:
            out[term] = [r[0] for r in _plain(self.conn, "SELECT k.id FROM knowledge_cards_fts f JOIN knowledge_cards k ON k.id = f.rowid "
                                              "WHERE f.knowledge_cards_fts MATCH ? AND +k.status = 'active' AND instr(k.terms_json, ?) > 0", f'terms : "{term}"', f'"{term}"')]
        return out


# --- the edges ------------------------------------------------------------------------------------------------------------------
# For each type of node one function for its edges, and one for the nodes at their other ends alone: that is all that is counted of what is cut away.

class Edges:
    def __init__(self) -> None:
        self.found: dict[Edge, tuple[int, str | None]] = {}
        self.beyond: list[Iterator[set[Node]]] = []  # nodes at the other ends whose edge is too weak to show them: read only as far as they are counted
        self.short: set[str] = set()  # the terms with cards among these

    def add(self, kind: str, a: Node, b: Node, day: str | None, n: int = 1) -> None:
        edge = kind, a, b
        if had := self.found.get(edge):
            n, day = n + had[0], had[1] if day is None or had[1] is not None and had[1] < day else day
        self.found[edge] = n, day

    def join(self, other: Edges) -> None:
        """An edge that is found from both of its ends is one edge: each function gives it whole."""
        self.found.update(other.found)
        self.beyond += other.beyond
        self.short |= other.short

    def ends(self) -> set[Node]:
        return {node for _, a, b in self.found for node in (a, b)}


def _backers(quotes: Iterable[Quote]) -> dict[int, dict[str, str]]:
    """Of each card, who says it and since when."""
    out: dict[int, dict[str, str]] = {}
    for card, _, person, said, against in quotes:
        if person and not against:
            who = out.get(card)
            if who is None:
                out[card] = {person: said}
            elif said < who.get(person, "9999"):
                who[person] = said
    return out


def _terms(store: Store, cards: Iterable[int]) -> list[tuple[int, list[str]]]:
    return [(card, list(dict.fromkeys(loads(terms, [])))) for card, terms in store.rows(f"SELECT id, terms_json FROM knowledge_cards WHERE id {AMONG}", cards)]


def _links(store: Store, cards: set[int], spoken: dict[int, Any]) -> list[tuple[int, int, str, str]]:
    links = store.links(cards)
    if store.when.open:
        return links
    there = spoken.keys() | store.spoken({c for a, b, *_ in links for c in (a, b)} - cards).keys()
    return [l for l in links if l[0] in there and l[1] in there]  # a card of which nobody spoke in these days is not there


def _of_cards(store: Store, cards: set[int]) -> Edges:
    out = Edges()
    for card, content, person, said, against in store.quotes_of(cards):
        if person and not against:
            out.add("said", ("person", person), ("card", card), said)
        out.add("from", ("card", card), ("content", content), said)
    spoken = store.spoken(cards)
    for card, terms in _terms(store, spoken):
        for term in terms:
            out.add("about", ("card", card), ("term", term), *spoken[card])
    for a, b, kind, day in _links(store, cards, spoken):
        one, two = (b, a) if kind in EVEN and b < a else (a, b)
        out.add(kind, ("card", one), ("card", two), day)
    return out


def _beside_cards(store: Store, cards: set[int]) -> Iterator[set[Node]]:
    quotes = store.quotes_of(cards)
    yield {("content", c) for c in {content for _, content, *_ in quotes}} | {("person", p) for p in {person for _, _, person, _, against in quotes if not against} if p}
    spoken = store.spoken(cards)
    yield {("card", c) for c in {c for a, b, *_ in _links(store, cards, spoken) for c in (a, b)}}
    yield {("term", t) for t in {t for _, terms in _terms(store, spoken) for t in terms}}


def _of_contents(store: Store, contents: set[str]) -> Edges:
    out = Edges()
    for card, content, _, said, _ in store.quotes("content_id", contents):
        out.add("from", ("card", card), ("content", content), said)
    return out


def _beside_contents(store: Store, contents: set[str]) -> Iterator[set[Node]]:
    yield {("card", card) for card, *_ in store.quotes("content_id", contents)}


def _of_terms(store: Store, terms: set[str]) -> Edges:
    """The edges to the cards with the most quotes, `MOST` of each term. This edge alone shows no other card: `MOST` cards go before it. Another edge can: a link in both
    directions counts 2, also when the card has one quote. It is there with its strength, so the choice of the nodes is right, and `_left_out` gives a card that it shows its edge to the term."""
    out = Edges()
    for term in sorted(terms):
        cards: list[int] = []
        rest = _with(store, term)
        for some in rest:
            cards += some
            if len(cards) >= MOST:
                break
        for card, (day, n) in store.spoken(cards[:MOST]).items():
            out.add("about", ("card", card), ("term", term), day, n)
        out.beyond.append({("card", card) for card in some} for some in chain([cards[MOST:]], rest))
        if len(cards) >= MOST:
            out.short.add(term)
    return out


def _left_out(store: Store, edges: Edges, nodes: Iterable[Node]) -> Edges:
    """The edges that `_of_terms` has left out between its terms and the cards among these nodes."""
    out, cards = Edges(), sorted(i for type_, i in nodes if type_ == "card")
    for term in sorted(edges.short):
        for card, (day, n) in store.spoken(store.with_term(term, [c for c in cards if ("about", ("card", c), ("term", term)) not in edges.found])).items():
            out.add("about", ("card", card), ("term", term), day, n)
    return out


def _with(store: Store, term: str) -> Iterator[list[int]]:
    """The cards of a term, some at a time, most quotes first."""
    found = [card for card, _ in store.cards_by_quotes(term)]
    return (store.with_term(term, found[i:i + AT_ONCE]) for i in range(0, len(found), AT_ONCE))


def _beside_terms(store: Store, terms: set[str]) -> Iterator[set[Node]]:
    return ({("card", card) for card in some} for term in sorted(terms) for some in _with(store, term))


class _Around(NamedTuple):
    """What some people say, and what is said of the same claims."""

    mine: list[Quote]  # each with its person
    owns: list[tuple[str, str, int, str | None]]
    said: dict[int, dict[str, str]]  # of their cards
    against: list[tuple[dict[str, str], dict[str, str]]]  # who says the one card and who the other, for each open contradiction of theirs


def _around(store: Store, people: set[str]) -> _Around:
    everyone = {i for p in people for i in (p, *store.family.get(p, ()))}
    of_theirs = store.quotes_of(r[0] for r in store.rows(f"SELECT DISTINCT card_id FROM card_citations WHERE person_id {AMONG} AND withdrawn_at IS NULL", everyone))
    mine = [quote for quote in of_theirs if quote[2] in people and not quote[4]]
    cards = {card for card, *_ in mine}
    first, last = store.when.first or "", store.when.last or "9999"
    owns = [(store.lead.get(owner, owner), source, n, day) for source, owner, n, day in store.rows(  # an owner of whom it is not settled is none, as with a speaker
        "SELECT s.id, s.person_id, COUNT(c.id), MIN(substr(c.published_at, 1, 10)) FROM sources s LEFT JOIN contents c ON c.source_id = s.id "
        f"AND ('{first}' = '' AND '{last}' = '9999' OR substr(c.published_at, 1, 10) BETWEEN '{first}' AND '{last}') WHERE s.person_id {AMONG} AND "
        "EXISTS (SELECT 1 FROM person_appearances a WHERE a.person_id = s.person_id AND a.content_id IS NULL AND a.source_id = s.id AND a.match_status = 'confirmed') GROUP BY s.id", everyone)
        if n or store.when.open]
    said = _backers(quote for quote in of_theirs if quote[0] in cards)
    pairs = store.contradictions(said)
    known = said | _backers(store.quotes_of({c for pair in pairs for c in pair} - said.keys()))
    return _Around(mine, owns, said, [(known.get(a, {}), known.get(b, {})) for a, b in pairs])


def _of_people(store: Store, people: set[str]) -> Edges:
    out, around = Edges(), _around(store, people)
    for card, _, person, day, _ in around.mine:
        out.add("said", ("person", person), ("card", card), day)
    for owner, source, n, day in around.owns:
        out.add("owns", ("person", owner), ("source", source), day, n)
    for all_ in around.said.values():
        for p in all_.keys() & people if len(all_) > 1 else ():
            for q_, day in all_.items():
                if q_ > p or q_ not in people:
                    out.add("agrees", ("person", min(p, q_)), ("person", max(p, q_)), max(day, all_[p]))
    for one, two in around.against:
        _disagree(out, one, two, people)
    return out


def _disagree(out: Edges, one: dict[str, str], two: dict[str, str], people: set[str]) -> None:
    """One contradiction: who says the one card, and who the other. One of the two is among `people`."""
    since: dict[tuple[str, str], str] = {}  # two people who both say both cards disagree once
    for p, day in one.items():
        for q_ in two if p in people else two.keys() & people:
            if p != q_:
                pair, both = (min(p, q_), max(p, q_)), max(day, two[q_])
                since[pair] = min(since.get(pair, both), both)
    for (p, q_), day in since.items():
        out.add("disagrees", ("person", p), ("person", q_), day)


def _between(store: Store, people: set[str]) -> Edges:
    """`agrees` and `disagrees` where both ends are among these people: what others say is not read."""
    out = Edges()
    everyone = {i for p in people for i in (p, *store.family.get(p, ()))}
    said = _backers(store.quotes("person_id", everyone))
    for all_ in said.values():
        for p, day in all_.items() if len(all_) > 1 else ():
            for q_, other in all_.items():
                if p < q_:
                    out.add("agrees", ("person", p), ("person", q_), max(day, other))
    for a, b in store.contradictions(said, both=True):
        _disagree(out, said.get(a, {}), said.get(b, {}), people)
    return out


def _beside_people(store: Store, people: set[str]) -> Iterator[set[Node]]:
    around = _around(store, people)
    others = {p for all_ in around.said.values() for p in all_}
    for one, two in around.against:
        for here, there in ((one, two), (two, one)):
            if here.keys() & people:
                others |= there.keys()
    yield {("card", card) for card, *_ in around.mine} | {("source", source) for _, source, *_ in around.owns} | {("person", p) for p in others}


OF: dict[str, tuple[Callable[[Store, set[Any]], Edges], Callable[[Store, set[Any]], Iterator[set[Node]]]]] = {  # a source has one edge only, to its owner
    "card": (_of_cards, _beside_cards), "person": (_of_people, _beside_people), "term": (_of_terms, _beside_terms), "content": (_of_contents, _beside_contents)}


def _by_type(nodes: Iterable[Node]) -> dict[str, set[Any]]:
    out: dict[str, set[Any]] = defaultdict(set)
    for type_, id_ in nodes:
        if type_ in OF:
            out[type_].add(id_)
    return out


def edges_of(store: Store, nodes: Iterable[Node]) -> Edges:
    """Every edge with one of the nodes as an end."""
    out = Edges()
    for type_, ids in _by_type(nodes).items():
        out.join(OF[type_][0](store, ids))
    return out


def edges_among(store: Store, nodes: set[Node]) -> Edges:
    """The edges between these nodes that do not lead to a source. A card gives all of its own, so only two people are left."""
    kind = _by_type(nodes)
    out = _of_cards(store, kind["card"]) if kind["card"] else Edges()
    if len(kind["person"]) > 1:
        out.join(_between(store, kind["person"]))
    return out


def beside(store: Store, nodes: Iterable[Node]) -> Iterator[set[Node]]:
    """The nodes at the other ends of `edges_of`, some at a time, and some of the nodes themselves. The cards first: beside them stands the most."""
    for type_, ids in sorted(_by_type(nodes).items()):
        asked = sorted(ids)
        for i in range(0, len(asked), AT_ONCE):
            yield from OF[type_][1](store, set(asked[i:i + AT_ONCE]))


def count(there: set[Node], more: Iterable[set[Node]]) -> int:
    """Puts `more` into `there` until these are more than `COUNTED`; a number above it says only that."""
    for nodes in more if len(there) <= COUNTED else ():
        there |= nodes
        if len(there) > COUNTED:
            break
    return len(there)


# --- the graph ------------------------------------------------------------------------------------------------------------------

def start(conn: sqlite3.Connection, name: str) -> Node:
    """`card:40`, `person:ada-example`, `term:ema_10`, `content:youtube:abc`: the node that it leads to after all merges."""
    type_, _, id_ = name.partition(":")
    if type_ not in ROOTS or not id_:
        raise CliError("USAGE", f"{name!r} names no node", "card:<number>, person:<id>, term:<key> or content:<id>")
    if type_ == "card":
        number = int(id_) if id_.isdecimal() and len(id_) < 18 else -1
        number = support.leads(conn, "knowledge_cards", [number])[number]
        row = conn.execute("SELECT status FROM knowledge_cards WHERE id = ?", (number,)).fetchone()
        if row and row["status"] != "active":
            raise CliError("NOT_FOUND", f"card {number} is {row['status']}, so it stands in no graph", f"`fsh card get {number}` shows it")
        node: Node = ("card", number)
    elif type_ == "person":
        node = ("person", support.leads(conn, "persons", [id_])[id_])
        row = conn.execute("SELECT 1 FROM persons WHERE id = ?", (node[1],)).fetchone()
    elif type_ == "term":
        row = conn.execute("SELECT term, merged_into FROM vocabulary WHERE term = ?", (id_,)).fetchone()
        seen = set()
        while row and row["merged_into"] and row["term"] not in seen:
            seen.add(row["term"])
            row = conn.execute("SELECT term, merged_into FROM vocabulary WHERE term = ?", (row["merged_into"],)).fetchone()
        node = ("term", row["term"] if row else id_)
    else:
        node = ("content", id_)
        row = conn.execute("SELECT 1 FROM contents WHERE id = ?", (id_,)).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"{type_} {id_} not found")
    return node


LABELS = {"card": "SELECT id, subject FROM knowledge_cards WHERE id", "person": "SELECT id, canonical_name FROM persons WHERE id", "term": "SELECT term, label FROM vocabulary WHERE term",
          "content": "SELECT id, COALESCE(title, url) FROM contents WHERE id", "source": "SELECT id, COALESCE(title, url) FROM sources WHERE id"}


def shown(conn: sqlite3.Connection, nodes: list[Node], today: str) -> list[dict[str, Any]]:
    """`value` is the support of a card today; nothing else has one."""
    label: dict[Node, str] = {}
    for type_, sql in LABELS.items():
        if ids := [i for t, i in nodes if t == type_]:
            label |= {(type_, i): text for i, text in _plain(conn, f"{sql} {AMONG}", dumps(ids)) if text}
    value = support.of_cards(conn, [i for t, i in nodes if t == "card"], support.day_number(today))
    return [{"id": f"{t}:{i}", "type": t, "label": label.get((t, i), str(i)), "value": value[i]["value"] if t == "card" else None} for t, i in nodes]


def _next(edges: Edges, known: set[Node]) -> list[Node]:
    """The new nodes at the other ends: the one with the strongest edge first, then the lower id."""
    best: dict[Node, int] = {}
    for (_, a, b), (n, _) in edges.found.items():
        for node in (a, b):
            if node not in known and best.get(node, -1) < n:
                best[node] = n
    return sorted(best, key=lambda node: (-best[node], node))


def graph(conn: sqlite3.Connection, name: str, depth: int, limit: int, when: Period, today: str) -> dict[str, Any]:
    if not 1 <= limit <= MOST:
        raise CliError("USAGE", f"--limit goes from 1 to {MOST}")
    store, root = Store(conn, when), start(conn, name)
    edges = edges_of(store, [root])
    near = _next(edges, {root})
    # A neighbour goes before what stands behind it, so every node that is left has its way to the first one.
    nodes, there = [root, *near][:limit], edges.ends() | {root}
    if depth == 2 and len(there) <= limit:
        edges.join(edges_of(store, near))
        nodes, there = [*nodes, *_next(edges, there)][:limit], there | edges.ends()
        edges.join(_left_out(store, edges, nodes))
    total = count(there, chain.from_iterable(edges.beyond))
    if depth == 2 and 1 + len(near) > limit:  # nothing behind the neighbours is shown, but it counts
        edges.join(edges_among(store, set(nodes) - ({root} if root[0] == "person" else set())))  # what leads to the root is there
        total = count(there, beside(store, there - {root}))
    kept = set(nodes)
    lines = sorted((-n, a, b, kind, since) for (kind, a, b), (n, since) in edges.found.items() if a in kept and b in kept)
    return {"nodes": shown(conn, nodes, today), "edges": [{"a": f"{a[0]}:{a[1]}", "b": f"{b[0]}:{b[1]}", "kind": kind, "n": -n, "since": since} for n, a, b, kind, since in lines],
            "cut": total > limit, "total": min(total, COUNTED), **({"more": True} if total > COUNTED else {})}


# --- month by month -------------------------------------------------------------------------------------------------------------

def _months(first: int, last: int) -> list[tuple[str, int]]:
    """Each month with the day on which it is looked at: its last one, and today in the month that is not over."""
    out, day = [], date.fromordinal(first).replace(day=1)
    while day.toordinal() <= last:
        after = date(day.year + day.month // 12, day.month % 12 + 1, 1)
        out.append((f"{day:%Y-%m}", min(after.toordinal() - 1, last)))
        day = after
    return out


def timeline(conn: sqlite3.Connection, name: str, today: str) -> dict[str, Any]:
    """For each month what the store knew at its end (CNF-R5). A quote is new in the month in which it began to count, not in the one in which it was said."""
    root, now, store = start(conn, name), support.day_number(today), Store(conn)
    own = root[0] == "card"
    if own:
        cards = {root[1]}
    elif root[0] == "term":
        cards = set(store.cards_of([root[1]])[root[1]])
    else:
        column, ids = ("person_id", [root[1], *store.family.get(root[1], ())]) if root[0] == "person" else ("content_id", [root[1]])
        cards = {r[0] for r in store.rows(f"SELECT DISTINCT c.card_id FROM card_citations c WHERE c.{column} {AMONG} AND NOT {GONE.format('c.card_id')}", ids)}
    past = support.histories(conn, cards)
    content = {r[0] for r in store.rows(f"SELECT id FROM card_citations WHERE content_id {AMONG}", [root[1]])} if root[0] == "content" else set()

    def its(q: support.Said) -> bool:
        return q.person == root[1] if root[0] == "person" else root[0] != "content" or q.quote in content

    days = [q.on for said, _ in past.values() for q in said if its(q)]
    out: list[dict[str, Any]] = []
    before: dict[tuple[int, int], bool] = {}
    value: dict[int, int | None] = {}
    for month, day in _months(min(days), now) if days else ():
        count = {(card, q.quote): q.against for card, (said, against) in past.items() for q in (support.counted(said, against, day) if own else support.known(said, day)) if its(q)}
        new = [side for key, side in count.items() if before.get(key) is not side]
        line: dict[str, Any] = {"month": month, "for": new.count(False), "against": new.count(True)}
        number = {card: support.support(*past[card], day)["value"] for card in {card for card, _ in count} | value.keys()}
        if own:
            line["support"] = number.get(root[1])
        else:  # a number belongs to a claim, so here the claims stand whose number changed the most
            changed = sorted((-abs((v or 0) - (value.get(card) or 0)), card) for card, v in number.items() if v != value.get(card))
            line["cards"] = [{"id": f"card:{card}", "support": number[card], "before": value.get(card)} for _, card in changed[:CHANGES]]
            line["changed"] = len(changed)
        out.append(line)
        before, value = count, number
    return {"node": shown(conn, [root], today)[0], "months": out}
