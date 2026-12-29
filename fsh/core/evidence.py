"""Who is meant? Decides whether a mention (contract C5: one person as a source names them) is a person we know.

`judge` is a pure function: no database, no clock, no file. The database (`fsh/core/persons.py`) and the score (`fsh eval score people`) both ask it,
so there is one rule. Two kinds of evidence (plan v2, "People: who said it"; PPL-R1 in `logic.json`):

- Proof: the same account on the same platform (its id, or its handle where one side has no id); the same ORCID iD or SEC company number (CIK); or a
  page known to be the person's and the account that link to each other.
- Hints: they only order the review list (`POINTS`).

The same OpenAlex author id is a hint: it was right for 480 of the 500 authors of set B (96.0 %), and a proof needs 98 %. It still speaks against a link to
somebody else.

Proof for exactly one person, and nothing against it: `linked`. No proof and no hints: `new`. Everything else, also a name that may be no person's:
`review`."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Any, Collection, Iterable, Mapping, NamedTuple
from urllib.parse import urlsplit

POINTS = {"page links to the account": 40, "same OpenAlex author id": 40, "account links to the page": 20, "equal full name": 20, "same employer": 15, "similar name": 10,
          "same co-author or show": 10, "same topics": 5}
REVIEW_FROM = 10  # points: every hint opens a question, but the same topics alone (5) do not: true of thousands, they would bury the good ones
SHARED = frozenset(("same employer", "same co-author or show", "same topics"))  # true of many people at once
SAME_OPENALEX = "same OpenAlex author id"
TIES = frozenset(("page links to the account", "account links to the page", SAME_OPENALEX))  # with proof: what ties a known person to a mention, see `tied`
MOST_CANDIDATES = 10  # shown for one mention; everybody with proof is always shown

# What an agent's answer may do without the owner (issue 20). Empty: nothing.
ALONE = ("new",)
_NOT_THEM = ("name", "other-id", "not-true")
GROUNDS = {"same": ("page", "link", "detail", "id"), "new": _NOT_THEM, "not-same": _NOT_THEM, "no-person": ("company", "parody")}  # the words of `skills/fsh-people/session/review.md`

FIELDS = ("content_id", "seq", "role", "name", "platform", "account_id", "handle", "affiliation", "registry", "links")
ROLES = ("account", "author", "host", "guest", "filer", "speaker")


def mention(**given: Any) -> dict[str, Any]:
    """A mention without the fields the source does not state."""
    if unknown := set(given) - set(FIELDS):
        raise TypeError(f"no field of a mention: {', '.join(sorted(unknown))}")
    given["registry"] = {k: v for k, v in (given.get("registry") or {}).items() if v}
    return {k: given[k] for k in FIELDS if given.get(k) not in (None, "", [], {})}


def authors(names: Iterable[str | None]) -> dict[str, Any]:
    """`extra` of a record whose source names its authors, and nothing more."""
    return {"people": found} if (found := [mention(role="author", name=n.strip()) for n in names if n and n.strip()]) else {}


def posters(platform: str, segments: Iterable[Mapping[str, Any]], names_only: bool = False) -> dict[str, Any]:
    """`extra` of a thread: every account in it once, at its first post. `names_only`: the platform calls the shown name a handle, and only the id is unique."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for s in segments:
        a = s.get("author") or {}
        handle, native = a.get("handle"), a.get("platform_user_id")
        m = mention(role="account", seq=s["seq"], platform=platform, account_id=native, handle=None if names_only else handle, name=handle if names_only else a.get("display_name"))
        if native or handle and not names_only:
            found.setdefault((str(native or ""), "" if native else handle_of(handle)), m)
    return {"people": list(found.values())} if found else {}


# --- ids, in one form -----------------------------------------------------------------------------------------------------

def orcid(value: Any) -> str | None:
    """`0000-0002-1825-0097`, also from its address. None when the last digit is wrong: such an iD proves nothing."""
    m = re.search(r"(?<![\dA-Za-z])(\d{4})-?(\d{4})-?(\d{4})-?(\d{3}[\dXx])(?![\dA-Za-z])", str(value or ""))
    if not m:
        return None
    digits, total = "".join(m.groups()).upper(), 0
    for d in digits[:15]:
        total = (total + int(d)) * 2
    return "-".join(digits[i:i + 4] for i in (0, 4, 8, 12)) if digits[15] == "0123456789X"[(12 - total % 11) % 11] else None


def openalex(value: Any) -> str | None:
    """`A5023888391`, also from its address."""
    m = re.fullmatch(r"(?:https?://)?(?:(?:api\.)?openalex\.org/)?(?:authors/|people/)?(A\d+)/?", str(value or "").strip(), re.I)
    return m[1].upper() if m else None


def cik(value: Any) -> str | None:
    """An SEC company number without the zeros in front."""
    m = re.fullmatch(r"(?:CIK)?0*([1-9]\d{0,9})", str(value or "").strip().replace(" ", ""), re.I)
    return m[1] if m else None


REGISTRY = {"orcid": orcid, "openalex": openalex, "cik": cik}
PROVES = ("orcid", "cik")  # these tell a person; the OpenAlex id only points to one
SAYS = {"orcid": "ORCID iD", "openalex": "OpenAlex author id", "cik": "company number (CIK)"}


def registry_of(given: Mapping[str, Any] | None) -> dict[str, frozenset[str]]:
    """The ids that can be compared; each may be one value or a list."""
    out = {}
    for kind, read in REGISTRY.items():
        value = (given or {}).get(kind)
        if ids := frozenset(filter(None, map(read, value if isinstance(value, (list, tuple, set, frozenset)) else [value]))):
            out[kind] = ids
    return out


# --- accounts -------------------------------------------------------------------------------------------------------------

ONE_NAME = {"twitter": "x", "x.com": "x", "twitter.com": "x", "yt": "youtube", "hn": "hackernews", "bsky": "bluesky"}


def platform_of(name: str | None) -> str:
    p = (name or "").strip().casefold()
    return ONE_NAME.get(p, p)


def platform_names(name: str | None) -> list[str]:
    """Every way in which a stored row may write this platform."""
    p = platform_of(name)
    return [p, *(old for old, new in ONE_NAME.items() if new == p)]


def handle_of(handle: str | None) -> str:
    return re.sub(r"^(@|/?u/)", "", unicodedata.normalize("NFKC", handle or "").strip().casefold()).strip()


class Account(NamedTuple):
    platform: str
    account_id: str = ""
    handle: str = ""


def account(given: Mapping[str, Any]) -> Account | None:
    """The account in a mention or in what is known of a person."""
    a = Account(platform_of(given.get("platform")), str(given.get("account_id") or "").strip(), handle_of(given.get("handle")))
    return a if a.platform and (a.account_id or a.handle) else None


def same_account(a: Account | None, b: Account | None) -> bool:
    """By the id. The handle says it only where one side has no id: handles change hands."""
    if a is None or b is None or a.platform != b.platform:
        return False
    if a.account_id and b.account_id:
        return a.account_id == b.account_id
    return bool(a.handle) and a.handle == b.handle


_HOSTS = {"x.com": "x", "twitter.com": "x", "mobile.twitter.com": "x", "bsky.app": "bluesky", "github.com": "github", "youtube.com": "youtube", "m.youtube.com": "youtube", "reddit.com": "reddit",
          "old.reddit.com": "reddit", "medium.com": "medium", "linkedin.com": "linkedin", "instagram.com": "instagram", "threads.net": "threads", "threads.com": "threads", "tiktok.com": "tiktok",
          "facebook.com": "facebook", "t.me": "telegram", "news.ycombinator.com": "hackernews", "tradingview.com": "tradingview", "stocktwits.com": "stocktwits"}
_PATHS = {"bluesky": r"/profile/([^/]+)", "youtube": r"/(@[^/]+)", "reddit": r"/(?:u|user)/([^/]+)", "medium": r"/(@[^/]+)", "linkedin": r"/in/([^/]+)", "threads": r"/(@[^/]+)", "tiktok": r"/(@[^/]+)",
          "tradingview": r"/u/([^/]+)"}
_NO_ACCOUNT = frozenset("about explore features hashtag home i intent login marketplace messages notifications orgs p privacy search settings share sharer signup terms topics tos watch groups pages profile.php".split())


def account_in(url: str) -> Account | None:
    """The account whose own page this address is, as `https://x.com/name`. A post or a list of that account is not its page."""
    parts = urlsplit(url.strip() if "//" in url else f"//{url.strip()}")
    host = (parts.hostname or "").removeprefix("www.")
    if host.endswith(".substack.com") and parts.path in ("", "/"):
        return Account("substack", handle=handle_of(host.removesuffix(".substack.com")))
    platform, path = _HOSTS.get(host), parts.path.rstrip("/")
    if not platform:
        return None
    if platform == "hackernews":
        m = re.fullmatch(r"id=([\w-]+)", parts.query) if path == "/user" else None
        return Account(platform, handle=handle_of(m[1])) if m else None
    if platform == "youtube" and (m := re.fullmatch(r"/channel/(UC[\w-]{22})", path)):
        return Account(platform, m[1])
    m = re.fullmatch(_PATHS.get(platform, r"/([^/]+)"), path)
    if not m or m[1].casefold() in _NO_ACCOUNT:
        return None
    return Account(platform, m[1]) if m[1].startswith("did:") else Account(platform, handle=handle_of(m[1]))


def page_key(url: str) -> str:
    """An address without what does not make it another page: `http` or `https`, `www.`, the case of the host, a last slash, the part behind `#`,
    marks of a campaign. The path keeps its case: `github.com/a` and `github.com/b` are two pages."""
    parts = urlsplit(url.strip() if "//" in url else f"//{url.strip()}")
    try:
        port = parts.port
    except ValueError:
        port = None
    host = (parts.hostname or "").rstrip(".").removeprefix("www.") + (f":{port}" if port not in (None, 80, 443) else "")
    query = "&".join(q for q in parts.query.split("&") if q and not re.match(r"(utm_\w+|fbclid|gclid|ref|ref_src)(=|$)", q))
    return host + parts.path.rstrip("/") + (f"?{query}" if query else "")


# --- names ----------------------------------------------------------------------------------------------------------------
# Compared without accents, titles, signs and word order.

_LETTERS = str.maketrans({"ł": "l", "đ": "d", "ð": "d", "ø": "o", "æ": "ae", "œ": "oe", "þ": "th", "ı": "i", "ħ": "h", "ŋ": "n", "ŧ": "t", "ſ": "s", "ə": "e", "ß": "ss"})
_SPELLED_OUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "å": "aa", "ø": "oe"})  # Müller and Mueller: similar, not equal
_TITLES = frozenset("dr prof professor mr mrs ms miss mx sir dame lord lady phd dphil cfa cpa cmt frm mba msc bsc esq hon rev".split())
_SHORT = """
abby: abigail | al: albert alan alfred alexander alvin | alex: alexander alexandra alexis alejandro alexandre aleksandr alexandros alessandro | andy: andrew andreas anders | angie: angela angelina
annie: ann anna anne | art: arthur | barb: barbara | becky: rebecca | ben: benjamin benedict bennett | bernie: bernard | bert: albert robert herbert | beth: elizabeth bethany | betty: elizabeth
bill: william | billy: william | bob: robert | bobby: robert | brad: bradley bradford | cathy: catherine | charlie: charles charlotte | chris: christopher christian christine christina
chuck: charles | cindy: cynthia lucinda | dan: daniel | danny: daniel | dave: david | deb: deborah debra | debbie: deborah debra | dick: richard | don: donald | doug: douglas | ed: edward edwin edgar edmund
eddie: edward edwin edgar | ellie: eleanor ellen | eric: frederic | ernie: ernest | fran: frances francis francesca | frank: francis franklin | fred: frederick alfred | gabe: gabriel | gene: eugene
geoff: geoffrey | gerry: gerald gerard | greg: gregory | gus: august augustus gustav | hal: harold harry | hank: henry | harry: harold henry harrison | herb: herbert | jack: john jackson | jake: jacob
jan: janet janice | jeff: jeffrey geoffrey jefferson | jen: jennifer | jenny: jennifer | jerry: gerald jerome jeremy | jess: jessica | jim: james | jimmy: james | jo: joanna josephine joanne
joe: joseph | joey: joseph | johnny: john jonathan | jon: jonathan | josh: joshua | judy: judith | kate: katherine catherine kathryn kathleen | kathy: katherine kathleen kathryn | katie: katherine kathryn catherine
ken: kenneth kendall | kenny: kenneth | kim: kimberly | larry: lawrence laurence | len: leonard | leo: leonard leopold leonardo | les: leslie lester | liz: elizabeth | lou: louis louise | luke: lucas | maggie: margaret
marty: martin | mat: matthew matthias | matt: matthew matthias | max: maximilian maxwell maxim | meg: margaret megan | mel: melvin melanie melissa | mick: michael | mike: michael mikhail miguel | mickey: michael | mitch: mitchell
molly: mary | nancy: ann | nate: nathan nathaniel | ned: edward edmund | nick: nicholas nicolas nikolai nicola | nicky: nicholas nicole | pam: pamela | pat: patrick patricia | patty: patricia | peg: margaret | peggy: margaret
penny: penelope | pete: peter | phil: philip phillip | ray: raymond | rich: richard | rick: richard frederick eric | ricky: richard | rob: robert | robbie: robert | rod: rodney roderick | ron: ronald | ronnie: ronald veronica
rosie: rose rosemary | roy: leroy | russ: russell | sally: sarah | sam: samuel samantha | sandy: alexander alexandra sandra | sasha: alexander alexandra aleksandr | seb: sebastian | sid: sidney | stan: stanley stanislav
steph: stephanie stephen | steve: stephen steven stefan | stu: stuart stewart | sue: susan suzanne | susie: susan suzanne | tammy: tamara | ted: theodore edward | teddy: theodore edward | terry: terence teresa theresa
theo: theodore theodor | tim: timothy | tina: christina martina valentina | toby: tobias | tom: thomas | tommy: thomas | tony: anthony antony antonio anton | val: valerie valentina valentin | vic: victor victoria | vicky: victoria
vince: vincent | walt: walter | wes: wesley | will: william wilfred | zach: zachary | zack: zachary
"""
SHORT_FORMS = {short.strip(): frozenset(long.split()) for short, _, long in (entry.partition(":") for line in _SHORT.strip().splitlines() for entry in line.split("|"))}


def _plain(text: str) -> str:
    """Without accents. Only the accents of Latin, Greek and Cyrillic letters go: in other scripts such a mark is a part of the letter."""
    apart = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", text).casefold())
    return unicodedata.normalize("NFC", re.sub("[\u0300-\u036f]", "", apart)).translate(_LETTERS)


def _split(text: str) -> tuple[str, ...]:
    text = re.sub(r"\b(ph)\.?\s?(d)\b\.?|\b(d)\.?\s?(phil)\b\.?", " ", text)
    return tuple(re.sub(r"[\W_]+", " ", re.sub(r"['’‘ʼ`´]", "", text)).split())


@lru_cache(maxsize=65536)
def spellings(name: str) -> tuple[tuple[str, str], ...]:
    """Each word without accents, and as it is written with `ue` for `ü`; sorted, without titles."""
    pairs = list(zip(_split(_plain(name)), _split(_plain(unicodedata.normalize("NFKC", name).casefold().translate(_SPELLED_OUT)))))
    return tuple(sorted(p for p in pairs if p[0] not in _TITLES) or sorted(pairs))


def words(name: str) -> tuple[str, ...]:
    """The words of a name, sorted."""
    return tuple(w for w, _ in spellings(name))


def name_key(name: str | None) -> str:
    return " ".join(words(name or ""))


def short_of(a: str, b: str) -> bool:
    """Ted and Theodore, Ted and Theo; not Alexander and Alexandra."""
    long_a, long_b = SHORT_FORMS.get(a, frozenset()), SHORT_FORMS.get(b, frozenset())
    return b in long_a or a in long_b or bool(long_a & long_b)


def short_or_long(word: str) -> frozenset[str]:
    """What a word of a name may stand for in another writing: `ted` for `theodore`, and the other way round."""
    return SHORT_FORMS.get(word, frozenset()) | {short for short, long in SHORT_FORMS.items() if word in long}


def _same_word(a: tuple[str, str], b: tuple[str, str]) -> bool:
    return a[0] == b[0] or a[0] == b[1] or a[1] == b[0]


def _one_word(a: tuple[str, str], b: tuple[str, str]) -> bool:
    x, y = a[0], b[0]
    return _same_word(a, b) or short_of(x, y) or 1 in (len(x), len(y)) and x[0] == y[0] and x.isalpha() and y.isalpha()


@lru_cache(maxsize=65536)
def compare_names(a: str, b: str) -> str | None:
    """`equal`: the same words. `similar`: every word of the shorter name has a word of its own in the longer one that is the same, its initial, its short
    form or its other spelling (Müller, Mueller), and at least one of them is the same whole word. The shorter name has two words or more."""
    left, right = sorted((spellings(a), spellings(b)), key=lambda n: (len(n), n))
    if left and [w for w, _ in left] == [w for w, _ in right]:
        return "equal"
    if len(left) < 2:
        return None

    def fits(i: int, free: tuple[tuple[str, str], ...], whole: bool) -> bool:
        if i == len(left):
            return whole
        return any(_one_word(left[i], w) and fits(i + 1, free[:j] + free[j + 1:], whole or len(w[0]) > 1 and _same_word(left[i], w)) for j, w in enumerate(free))

    return "similar" if len(left) <= 12 and fits(0, right[:12], False) else None


_LEGAL = frozenset("inc incorporated llc ltd limited plc corp corporation co company gmbh ag sa nv lp llp the".split())


@lru_cache(maxsize=65536)
def _employers(text: str) -> tuple[tuple[str, ...], ...]:
    """The employers in one text, several with `;` between them, without `Inc.` and the like."""
    return tuple(e for part in text.split(";") if (e := tuple(w for w in _split(_plain(part)) if w not in _LEGAL)))


def same_employer(a: str, b: str) -> bool:
    """The same words, or one stands as a whole in the other: a university in the address of its department."""
    def within(short: tuple[str, ...], long: tuple[str, ...]) -> bool:
        return len(short) > 1 and any(long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1))
    return any(x == y or within(x, y) or within(y, x) for x in _employers(a) for y in _employers(b))


_NO_PERSON = frozenset("""academy advisers advisors agency alerts analytics asset assets association associates authority banco bank banque blog bot broadcasting bureau capital center centre channel club college commission
committee community corp corporation council crypto daily department desk digest economics editorial editors exchange federation finance financial foundation fund funds gmbh group holdings inc insights institute institution insurance
investing investment investments journal lab labs limited llc llp ltd macro magazine management market markets media ministry money network news newsletter office official partners plc podcast press productions quarterly radio report
reports research review school securities services show signals society staff stocks studio studios team television times trading trust tv university ventures weekly""".split())


def may_be_no_person(m: Mapping[str, Any]) -> str | None:
    """Why the source does not say that this is a person. No proof and no hints would make somebody new of it, so somebody looks first."""
    name = str(m.get("name") or "")
    found = _split(_plain(name))
    if not found:
        return "no name is stated, only an account"
    if hit := next((w for w in found if w in _NO_PERSON), None):
        return f"`{hit}` stands in names of companies and channels"
    if "&" in name or found[0] == "the" or any(c.isdigit() for c in name):
        return "it is not written as the name of a person"
    if len(found) == 1 and m.get("role") == "account":
        return "an account with a name of one word"
    return None


# --- what is known of a person ----------------------------------------------------------------------------------------------

class Page(NamedTuple):
    url: str
    accounts: tuple[Account, ...] = ()  # those the page links to


class Person(NamedTuple):
    id: str
    names: tuple[str, ...] = ()
    accounts: tuple[Account, ...] = ()
    pages: tuple[Page, ...] = ()  # known to be the person's, for a reason that is stored
    registry: Mapping[str, frozenset[str]] = {}  # only read
    employers: tuple[str, ...] = ()
    topics: frozenset[str] = frozenset()
    beside: frozenset[str] = frozenset()  # co-authors and shows, see `beside_key`


def beside_key(name: str) -> str:
    return "with " + name_key(name)


def person(given: Mapping[str, Any]) -> Person:
    """From the form of `evals/people/set_a.json`; the database fills in the same one."""
    accounts = list(dict.fromkeys(a for g in given.get("accounts", []) if (a := account(g))))
    # An account whose id is known is told by its id: its old handle alone no longer speaks for the person when somebody else has it.
    held = {(a.platform, a.handle) for a in accounts if a.account_id and a.handle}
    accounts = [a for a in accounts if a.account_id or (a.platform, a.handle) not in held]
    pages = tuple(Page(p["url"], tuple(a for g in p.get("accounts", []) if (a := account(g)))) for p in given.get("pages", []))
    employers = given.get("employer") or ()
    return Person(given["id"], tuple(n for n in given.get("names", []) if n), tuple(accounts), pages, registry_of(given.get("registry")),
                  (employers,) if isinstance(employers, str) else tuple(employers), frozenset(_plain(t).strip() for t in given.get("topics", [])), frozenset(given.get("beside", [])))


# --- the judgement ------------------------------------------------------------------------------------------------------------

class Candidate(NamedTuple):
    id: str
    proof: tuple[str, ...]
    hints: tuple[tuple[str, int], ...]
    against: tuple[str, ...]

    @property
    def points(self) -> int:
        return sum(p for _, p in self.hints)


class Verdict(NamedTuple):
    status: str  # linked, review, new
    person: str | None  # of `linked`
    candidates: tuple[Candidate, ...]  # best first; with `linked` the one it is
    why: str | None = None  # why nobody can say that it is a person


def _weigh(m: Mapping[str, Any], p: Person, beside: frozenset[str], topics: frozenset[str]) -> Candidate:
    """All that speaks for and against this one person, whoever else there is."""
    proof: list[str] = []
    hints: dict[str, int] = {}
    against: list[str] = []
    own, links = account(m), {page_key(u) for u in m.get("links", [])}
    if any(same_account(own, a) for a in p.accounts):
        proof.append(f"same account on {own.platform}")  # type: ignore[union-attr]
    stated = registry_of(m.get("registry"))
    for kind, ids in stated.items():
        known = p.registry.get(kind)
        if not known:
            continue
        if ids & known:
            if kind in PROVES:
                proof.append(f"same {SAYS[kind]}")
            else:
                hints[SAME_OPENALEX] = POINTS[SAME_OPENALEX]
        elif kind in PROVES:  # OpenAlex gives one person several ids
            against.append(f"another {SAYS[kind]}")
    for page in p.pages:
        there, back = any(same_account(own, a) for a in page.accounts), page_key(page.url) in links
        if there and back:
            proof.append("a page of the person and the account link to each other")
        elif there or back:
            said = "page links to the account" if there else "account links to the page"
            hints[said] = POINTS[said]
    if m.get("name"):
        likeness = {compare_names(str(m["name"]), n) for n in p.names}
        if said := "equal full name" if "equal" in likeness else "similar name" if "similar" in likeness else None:
            hints[said] = POINTS[said]
    if m.get("affiliation") and any(same_employer(str(m["affiliation"]), e) for e in p.employers):
        hints["same employer"] = POINTS["same employer"]
    if beside & p.beside:
        hints["same co-author or show"] = POINTS["same co-author or show"]
    if topics & p.topics:
        hints["same topics"] = POINTS["same topics"]
    return Candidate(p.id, tuple(dict.fromkeys(proof)), tuple(sorted(hints.items(), key=lambda h: (-h[1], h[0]))), tuple(against))


def _worth_a_look(c: Candidate, p: Person, beside: frozenset[str]) -> bool:
    if c.points < REVIEW_FROM:
        return False
    return any(what not in SHARED for what, _ in c.hints) or not any(beside_key(n) in beside for n in p.names)  # named beside the one meant: somebody else


def judge(m: Mapping[str, Any], people: Iterable[Person], *, beside: Collection[str] = (), topics: Collection[str] = (), refused: Collection[str] = ()) -> Verdict:
    """`beside`: co-authors and shows of the text; `topics`: its topics; `refused`: people of whom somebody has decided that they are not the one meant."""
    near, about = frozenset(beside), frozenset(_plain(t).strip() for t in topics)
    found = [c for p in people if (c := _weigh(m, p, near, about)).proof or p.id not in refused and _worth_a_look(c, p, near)]
    named = [c.id for c in found if SAME_OPENALEX in dict(c.hints)]
    if named:  # the proof names one person and the OpenAlex id only others: they contradict each other
        found = [c._replace(against=(*c.against, f"the OpenAlex author id is that of {', '.join(sorted(named))}")) if c.proof and c.id not in named else c for c in found]
    proven = [c for c in found if c.proof]
    if len(proven) == 1 and not proven[0].against and proven[0].id not in refused:
        return Verdict("linked", proven[0].id, (proven[0],))
    shown = []
    for c in found:
        more = [*c.against, *(["proof for another person too"] if c.proof and len(proven) > 1 else []), *(["decided before: not the same person"] if c.id in refused else [])]
        shown.append(Candidate(c.id, c.proof, c.hints, tuple(more)))
    shown.sort(key=lambda c: (not c.proof, -c.points, len(c.against), c.id))
    if shown:
        return Verdict("review", None, tuple(shown[:max(MOST_CANDIDATES, len(proven))]), may_be_no_person(m))
    why = may_be_no_person(m)
    return Verdict("review" if why else "new", None, (), why)


def tied(m: Mapping[str, Any], people: Iterable[Person], refused: Collection[str] = ()) -> list[str]:
    """The known people whom the data tie to this mention: with proof, a page link in one direction, or the same OpenAlex author id. An equal name, employer,
    field or co-author ties nobody. `refused`: those of whom the owner has said that they are not the one meant (PPL-R6)."""
    found = ((p.id, _weigh(m, p, frozenset(), frozenset())) for p in people if p.id not in refused)
    return [pid for pid, c in found if c.proof or any(what in TIES for what, _ in c.hints)]


# --- the same subject ---------------------------------------------------------------------------------------------------------
# "Not the same person" is said of an account or an id, else of a name in its source, so that the next text of the same account does not ask again.

def keys(m: Mapping[str, Any], source: str | None) -> list[str]:
    """Where a decision about this mention, or the mention itself, is looked up. Two mentions with a common key are compared by `same_subject`."""
    ids = registry_of(m.get("registry"))
    out = [f"{kind} {i}" for kind in PROVES for i in sorted(ids.get(kind, ()))]
    if own := account(m):
        out += [f"id {own.platform} {own.account_id}"] * bool(own.account_id) + [f"handle {own.platform} {own.handle}"] * bool(own.handle)
    out += [f"openalex {i}" for i in sorted(ids.get("openalex", ()))]
    if m.get("name") and name_key(str(m["name"])):
        out += [f"name {name_key(str(m['name']))} in {source}"] if source else []
    return out


def same_subject(a: Mapping[str, Any], source_a: str | None, b: Mapping[str, Any], source_b: str | None) -> bool:
    """An OpenAlex id alone makes no two mentions one subject: a decision about the one would then link the other by a hint."""
    one, two = account(a), account(b)
    if same_account(one, two):
        return True
    ids_a, ids_b = registry_of(a.get("registry")), registry_of(b.get("registry"))
    told_a, told_b = ({(kind, i) for kind in PROVES for i in ids.get(kind, ())} for ids in (ids_a, ids_b))
    if told_a & told_b:
        return True
    if (one or told_a) and (two or told_b) or not source_a or source_a != source_b:
        return False  # both are told by an id or an account, and these differ; or a name in another source
    here, there = ids_a.get("openalex", frozenset()), ids_b.get("openalex", frozenset())
    if here and there and not here & there:
        return False  # two authors of one paper with one name
    name, other = (name_key(str(m.get("name") or "")) for m in (a, b))
    return name == other and bool(name or here & there)


# --- what a reviewer sees -----------------------------------------------------------------------------------------------------

def shown(c: Candidate, p: Person) -> dict[str, Any]:
    """A candidate in `fsh review list`, and in the questions of the score."""
    known: dict[str, Any] = {
        "names": list(p.names), "employer": "; ".join(p.employers), "topics": sorted(p.topics)[:12], "accounts": [{k: v for k, v in a._asdict().items() if v} for a in p.accounts],
        "pages": [{"url": page.url, "links_to": [{k: v for k, v in a._asdict().items() if v} for a in page.accounts]} for page in p.pages],
        "ids": {k: sorted(v) for k, v in p.registry.items()}, "seen_with": sorted(b.removeprefix("with ") for b in p.beside)[:12]}
    return {"who": p.id, "points": c.points, "speaks_for": [*c.proof, *(f"{what} ({points})" for what, points in c.hints)], "speaks_against": list(c.against),
            "known": {k: v for k, v in known.items() if v}}
