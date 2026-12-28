"""New marks for a site whose layout has changed (`fsh site learn`, contract C10): an agent points at posts, and fsh works out by which marks each field of
them is found. It runs in the locked session of `fsh/agent/`, with the eight tools and `mark`.

The agent gives numbers of the last look and nothing else. fsh takes the element behind each number, collects its possible marks in a fixed order (those
that counted before, a property such as `itemprop`, a role, the pattern of a link, the place in the page), and tries each on every post that was pointed at,
with the same functions that `read` uses. New marks count when they give the same four fields for 14 of 15 posts on 3 pages (GAT-R5).

A page can talk the agent into pointing at the wrong place. Then the marks are wrong, `read` finds too few complete posts by them, and the steps break again.
More cannot come of it: a mark says where to look and never what may be opened, loaded or pressed (LAY-R3), its grammar holds no word of a page, and while
marks are learned nothing is stored."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Sequence
from urllib.parse import urlsplit

from fsh.browser import steps
from fsh.browser.outline import DESCRIBE, WALKER, Look, _clean
from fsh.browser.reader import HANGS, Reader, _form
from fsh.browser.steps import FIELDS, PAGE, WORDS, Steps
from fsh.core.output import CliError
from fsh.core.sites import Site

ITEMS, RIGHT, PAGES = 15, 14, 3  # GAT-R5
CHECK = 5  # posts in the check of marks that were tested before
OFFERED = {"item": 6, **dict.fromkeys(FIELDS, 10)}  # so many marks are tried for each field

# --- inside the page --------------------------------------------------------------------------------------

# What the numbers mean: of each post the elements of its fields, and the smallest element around them all.
_THINGS = r"""
[never, most] = [arg.never, 3000];
const el = n => n < 0 ? null : seen.nodes[n];
const above = (a, e) => { for (let x = e; x; x = up(x)) if (x === a) return true; return false; };
const common = es => { let a = es[0]; while (a && !es.every(e => above(a, e))) a = up(a); return a; };
const linkOf = e => e && (e.closest('a[href]') || e.querySelector('a[href]'));
const BUTTONS = 'button, [role="button"], input, select, textarea';
const things = arg.items.map(it => {
  const text = it.text.map(el), author = el(it.author), at = el(it.time), link = el(it.link);
  const all = [el(it.item), ...text, author, at, link].filter(Boolean), core = common(all);
  const time = at.closest('time') || at.querySelector('time') || at;
  let t = common(text);
  for (let p = up(t); p && p !== core && above(core, p); p = up(p)) {  // the whole text, when the agent has named one paragraph of it
    if ([author, at, link].some(e => e && above(p, e)) || [...p.querySelectorAll(BUTTONS)].some(b => !above(t, b))) break;
    t = p;
  }
  return {all, core, text: t, author, by: linkOf(author), time, link: linkOf(link)};
});
if (things.some(t => t.all.some(e => !e.isConnected))) return null;
"""

_OFFER = "(seen, arg) => { " + DESCRIBE + WALKER + _THINGS + r"""
const plain = e => {
  const tag = e.localName, out = [[], [], [], []], own = n => e.getAttribute(n);  // property, role, link, place
  if (own('itemprop')) out[0].push(`[itemprop='${own('itemprop')}']`);
  for (const r of ['author', 'bookmark']) if ((own('rel') || '').split(/\s+/).includes(r)) out[0].push(`[rel~='${r}']`);
  if (/^(time|article|main)$/.test(tag)) out[1].push(tag);
  if (own('role')) out[1].push(`${tag}[role='${own('role')}']`);
  if (tag === 'a') {
    if (e.querySelector('time')) out[2].push('a:has(time)');
    for (const w of arg.words) for (const p of [`a[href^='/${w}/']`, `a[href*='/${w}/']`]) out[2].push(p);
    out[2].push("a[href^='/@']");
  }
  if (tag.includes('-')) out[3].push(tag);
  for (const a of e.attributes) if (!/^(class|id|style|role|rel|href|src|title|itemprop|aria-.*|on.*)$/.test(a.name)) out[3].push(`${tag}[${a.name}]`);
  for (const c of [...e.classList].slice(0, 4)) out[3].push(`${tag}.${c}`);
  return out;
};
const fits = (e, s) => { try { return e.matches(s); } catch (x) { return false; } };
const names = e => {
  const out = plain(e), p = up(e), tag = e.localName;
  if (p && p.localName !== 'body') {
    const nth = [...p.children].filter(c => c.localName === tag).indexOf(e) + 1;
    for (const q of plain(p).flat().filter(s => fits(p, s)).slice(0, 3)) out[3].push(`${q} > ${tag}`, `${q} > ${tag}:nth-of-type(${nth})`);
  }
  out[3].push(tag);
  return out.map(list => list.filter(s => fits(e, s)));
};
const offer = {item: [], text: [], author: [], time: [], link: []};
const add = (field, e, attribute) => { if (e) names(e).forEach((list, order) => list.forEach(s => offer[field].push([order, s + attribute]))); };
for (const t of things) {
  let top = t.core;
  for (let n = 0; n < 8 && top; n++) {  // each element around the post, as long as no other post stands in it
    add('item', top, '');
    top = up(top);
    if (!top || top.localName === 'body' || things.some(o => o !== t && o.all.some(e => above(top, e)))) break;
  }
  add('text', t.text, '');
  add('author', t.author, ''); add('author', t.by, '@href');
  if (t.time.hasAttribute('datetime')) add('time', t.time, '@datetime');
  add('time', t.time, '');
  add('link', t.link, '@href');
}
return offer;
}"""

_TRY = "(seen, arg) => { " + DESCRIBE + WALKER + _THINGS + r"""
const joined = pieces => pieces.filter(p => p.kind === 'text' || p.kind === 'space' || p.kind === 'control' && p.said && JSON.parse(p.said).href !== null).map(p => p.text).join(' ').replace(/\s+/g, ' ').trim();
const cut = list => list.map(t => String(t).slice(0, 500));
marks = {item: 'x-none'};
const pointed = things.map(t => ({text: joined(textAt([t.text])).slice(0, 5000), by: words(t.author).slice(0, 500), page_of: t.by ? t.by.href : '', said: words(t.time).slice(0, 500),
  day: t.time.getAttribute('datetime') || '', link: t.link ? t.link.href : ''}));
const around = (e, item) => { for (let a = e; a; a = up(a)) if (a.matches && a.matches(item)) return a; return null; };
const tried = arg.offered.item.map(item => {
  marks = {item};
  const boxes = things.map(t => { const b = around(t.core, item); return b && t.all.every(e => around(e, item) === b) ? b : null; });
  return {many: [...document.querySelectorAll(item)].filter(e => seenBox(e, e.getBoundingClientRect())).length, posts: things.map((t, i) => {
    const box = boxes[i];
    if (!box || boxes.some((b, j) => j !== i && b === box)) return null;
    const whole = joined(textAt([t.text]));
    return {
      text: arg.offered.text.map(m => { const e = find(box, m); return !!whole && e.length > 0 && (e.length === 1 && e[0] === t.text || joined(textAt(e)) === whole); }),
      author: arg.offered.author.map(m => cut(taken(box, m))), time: arg.offered.time.map(m => cut(taken(box, m))), link: arg.offered.link.map(m => cut(taken(box, m).slice(0, 1).map(absolute)))};
  })};
});
return {pointed, tried};
}"""


# --- GAT-R5 -----------------------------------------------------------------------------------------------

class Shown(NamedTuple):
    """One post that was pointed at: on which page and kind of page, whether the marks that count now gave the same, and which of the tried ones did."""

    page: str
    kind: str
    now: bool
    fits: Mapping[str, Mapping[str, tuple[str, ...]]]  # mark of the item -> field -> the marks that gave what was pointed at, in their order


class Choice(NamedTuple):
    marks: Mapping[str, str]  # item and the four fields
    right: frozenset[str]  # the posts for which all four gave the same


def choices(seen: Mapping[str, Shown]) -> list[Choice]:
    """For each mark of the item the best marks of the fields, those with the most right posts first. Of equal ones the first in the order counts."""
    out = []
    for item in dict.fromkeys(i for s in seen.values() for i in s.fits):
        marks, right = {"item": item}, set(seen)
        for field in FIELDS:
            by: dict[str, set[str]] = {}
            for key, s in seen.items():
                for m in s.fits.get(item, {}).get(field, ()):
                    by.setdefault(m, set()).add(key)
            if not by:
                break
            marks[field] = max(by, key=lambda m: len(by[m]))
            right &= by[marks[field]]
        else:
            out.append(Choice(marks, frozenset(right)))
    return sorted(out, key=lambda c: -len(c.right))


def passes(right: int, items: int, pages: int) -> bool:
    """GAT-R5: the same four fields for 14 of 15 posts that were pointed at, on 3 pages. Whole numbers; with more posts the same part of them."""
    return items >= ITEMS and right * ITEMS >= RIGHT * items and pages >= PAGES


def counted(seen: Mapping[str, Shown], c: Choice) -> tuple[int, int, int]:
    """Right posts, all posts, and the different pages on which the marks gave a right one."""
    return len(c.right), len(seen), len({seen[k].page for k in c.right})


# --- the session ------------------------------------------------------------------------------------------

def _moment(text: str) -> datetime | None:
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _same(a: str, b: str) -> bool:
    """The same time, however it is written."""
    return bool(a) and (a == b or (x := _moment(a)) is not None and x == _moment(b))


def _place(address: str) -> str:
    u = urlsplit(address)
    return f"{u.netloc}{u.path.rstrip('/')}?{u.query}" if address else ""


class Learner(Reader):
    """The eight tools and `mark`. `read` stores nothing here."""

    TOOLS = {**Reader.TOOLS,
             "read": {**Reader.TOOLS["read"], "description": "Not used here: nothing is stored while marks are learned."},
             "mark": _form("Say which numbers of the last look belong to a post: first the pair with `item` (any number in the post), then its text, author, time and link; then the next post. For `link` the number of the page "
                           "itself stands for a page that shows one post. Loads nothing.", ["marks"],
                           marks={"type": "array", "minItems": 1, "maxItems": 120, "items": {"type": "object", "properties": {"id": {"type": "integer", "minimum": 0}, "field": {"enum": ["item", *FIELDS]}},
                                                                                             "required": ["id", "field"], "additionalProperties": False}})}
    LEARNS = True

    def __init__(self, site: Site, run: int, store: Callable[[dict[str, Any]], str | None] = lambda record: None) -> None:
        if steps.of(site.name) is None:
            raise CliError("UNSUPPORTED", f"{site.name} has no page of steps: its posts are read by the general rule for every page, and there is nothing to learn")
        super().__init__(site, run, store)
        assert self.steps
        self._was = self.steps
        self._seen: dict[str, Shown] = {}
        self._end_state = ""  # right: the check found nothing wrong; learned: new marks count

    def _told(self, s: Steps) -> dict[str, dict[str, Any]]:
        told = super()._told(s)
        return {**told, "read": self.TOOLS["read"]}

    def report(self) -> dict[str, Any]:
        """`result` is what fsh has found out, not what the agent says of it; None until the agent has called `done`."""
        assert self.steps
        best = next(iter(choices(self._seen)), None)
        right, items, pages = counted(self._seen, best) if best else (0, len(self._seen), 0)
        return {**super().report(), "items": 0, "next": [], "result": None if self._result is None else {"right": "nothing_new", "learned": "found"}.get(self._end_state, "not_readable"),
                "learned": {"outcome": self._end_state or "not enough", "posts": items, "right": right, "pages": pages}}

    def _see(self) -> Look:
        look = Look(self._on_a_page(), self.site.never, self._number + 1, self._account(), learn=True)
        self._number, self._last = look.last, look
        return look

    def _account(self) -> str:
        return self._login.account if self._login else ""

    def _read(self, ids: list[int]) -> str:
        return self._no("USAGE", "nothing is stored while marks are learned: point at posts with `mark`")

    def _mark(self, marks: list[dict[str, Any]]) -> str:
        now, look = self.steps, self._last_look()
        assert now
        if self._end_state:
            return self._no("USAGE", "it is settled: call done")
        kind = now.kind(look.address)
        if kind is None or self._answered >= 400:
            raise CliError("NOT_FOUND", f"this page is none of those whose posts fsh reads: {', '.join(steps.allowed(now, self._rules()).pages)}")
        whole, said = self._posts(marks, look)
        if whole:
            pointed = [p for m in marks if m["field"] in ("author", "link") and (p := look.number.get(m["id"]))]
            said += self._try(whole, look, kind, [urlsplit(look.address).path, *(p.text for p in pointed), *(urlsplit(str(p.el["href"])).path for p in pointed if p.el and p.el["href"])])
        return "\n".join([*said, self._settle(look, kind)])

    def _posts(self, marks: Sequence[Mapping[str, Any]], look: Look) -> tuple[list[dict[str, Any]], list[str]]:
        """The pairs as posts, with the elements behind their numbers. A post without one of its fields is left out, and said."""
        posts: list[dict[str, Any]] = []
        for m in marks:
            n, field = m["id"], m["field"]
            piece = look.number.get(n)
            if piece is None and not (n == look.whole and field == "link"):
                raise CliError("NOT_FOUND", f"nothing in the last look that can be the {field} has the number {n}")
            node = piece.node if piece else -1
            if field == "item":
                posts.append({"n": n, "item": node, "text": []})
            elif not posts:
                raise CliError("NOT_FOUND", "each post begins with its pair `item`")
            elif field == "text":
                posts[-1]["text"].append(node)
            else:
                posts[-1][field] = node
        lacks = {p["n"]: [f for f in FIELDS if f not in p or p[f] == []] for p in posts}
        return [p for p in posts if not lacks[p["n"]]], [f"post at {n}: left out, you named no {', no '.join(f)}" for n, f in lacks.items() if f]

    def _try(self, posts: list[dict[str, Any]], look: Look, kind: steps.Kind, names: Iterable[str]) -> list[str]:
        """Every mark that can be meant, on every one of these posts. `names`: words that stand for somebody here, so that no mark holds one."""
        arg = {"never": [n for n in self.site.never if not n.startswith("/")], "items": posts, "words": sorted(WORDS)}
        with self._browser.within(HANGS):
            offer = look.handle.evaluate(_OFFER, arg)
            if offer is None:
                raise CliError("NOT_FOUND", "the page has changed since the last look: look again")
            strangers = {w.lower() for t in names for w in re.findall(r"[\w-]{3,}", t)} - WORDS
            offered = {f: self._offered(f, offer[f], kind.marks()[f], strangers) for f in ("item", *FIELDS)}
            got = look.handle.evaluate(_TRY, {**arg, "offered": {"item": offered["item"], **{f: [steps.mark(f, m)._asdict() for m in offered[f]] for f in FIELDS}}})
        if got is None:
            raise CliError("NOT_FOUND", "the page has changed since the last look: look again")
        page, said = steps.identity(kind, look.address), []
        for i, post in enumerate(posts):
            real = got["pointed"][i]
            alone = post["link"] == -1
            link = look.address.partition("#")[0] if alone else str(real["link"])
            times = (look.time([real["day"]]), look.time([real["said"]]))
            text = _clean(str(real["text"])).strip()
            by = (look.author([real["page_of"]], True), look.author([real["by"]], False))
            lacks = steps.missing(text, by[0] or by[1], times[0] or times[1], link, lambda a: self._rules().page(a) is None)
            if lacks:
                said.append(f"post at {post['n']}: left out, what you named is no {', no '.join(lacks)} that fsh can use")
                continue
            fits: dict[str, dict[str, tuple[str, ...]]] = {}
            for item, tried in zip(offered["item"], got["tried"]):
                if (of := tried["posts"][i]) is None:
                    continue
                found: dict[str, tuple[str, ...]] = {"text": tuple(m for m, ok in zip(offered["text"], of["text"]) if ok is True)}
                found["author"] = tuple(m for m, v in zip(offered["author"], of["author"]) if (has := look.author(v, "@" in m)) and has == by[0 if "@" in m else 1])
                found["time"] = tuple(m for m, v in zip(offered["time"], of["time"]) if _same(look.time(v), times[0 if "@" in m and times[0] else 1]))
                found["link"] = tuple(m for m, v in zip(offered["link"], of["link"]) if (tried["many"] == 1 and alone if m == PAGE else not alone and bool(v) and _place(str(v[0])) == _place(link)))
                fits[item] = found
            was = kind.marks()
            right = all(was[f] in fits.get(was["item"], {}).get(f, ()) for f in FIELDS)
            key = hashlib.sha256((_place(link) if not alone or kind.link.selector == PAGE else text).encode()).hexdigest()[:16]
            self._seen[key] = Shown(page, kind.name, right, fits)  # the same post once more takes its own place
        return said

    @staticmethod
    def _offered(field: str, found: Iterable[Any], now: str, strangers: set[str]) -> list[str]:
        """The marks that are tried, in their order. What the grammar does not know is dropped, and what could hold a name or a word of an address."""
        out = {now: None}
        if field == "link":
            out[PAGE] = None
        for _, m in sorted(((int(o), str(m)) for o, m in found), key=lambda p: p[0]):
            named = re.sub(r"\[href[^\]]*\]", "", m).lower()
            if len(out) >= OFFERED[field]:
                break
            if re.search(r"\d{5}", m) or any(w in named for w in strangers):
                continue
            try:
                steps.mark(field, m)
            except ValueError:
                continue
            out[m] = None
        return list(out)

    def _settle(self, look: Look, kind: steps.Kind) -> str:
        """After each call: does the check end, or do new marks count?"""
        now, seen = self.steps, self._seen
        assert now
        if now.state == "tested":
            wrong = sum(not s.now for s in seen.values())
            if len(seen) < CHECK:
                return f"{len(seen)} of {CHECK} posts for the check of the marks" + (f"; {wrong} of them read as something else than you named" if wrong else "")
            self.steps = now = steps.check(now, not wrong)
            if now.state == "tested":
                self._end_state = "right"
                return "the marks still give what you named: call done"
        best = choices(seen)
        if not best:
            return f"{len(seen)} posts, and no marks fit them yet"
        why = ""
        for c in best:
            if not passes(*counted(seen, c)):
                break
            new = kind._replace(item=c.marks["item"], **{f: steps.mark(f, c.marks[f]) for f in FIELDS})
            with self._browser.within(HANGS):
                page = Look(self._on_a_page(), self.site.never, 0, self._account(), new, lambda a: self._rules().page(a) is None)
            if not steps.enough([p.missing for p in page.posts], new.least):  # the page as `read` would see it (LAY-R1)
                why = why or f"; but by them {sum(not p.missing for p in page.posts)} of {len(page.posts)} posts of this page are complete"
                continue
            there = {seen[k].kind for k in c.right}
            self.steps = steps.learned(now, [k._replace(item=new.item, **{f: getattr(new, f) for f in FIELDS}) if k.name in there else k for k in now.kinds])
            self._end_state = "learned"
            return "the new marks count: call done"
        right, items, pages = counted(seen, best[0])
        return f"{items} posts; the best marks give what you named for {right} of them, on {pages} pages{why}. It takes {ITEMS} posts on {PAGES} different pages, and {RIGHT} of {ITEMS} right"
