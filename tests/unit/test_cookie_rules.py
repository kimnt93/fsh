"""IMP-R1, IMP-R3 and IMP-R4 on the pure part of the import: whose cookies are taken, what an error says, and when nothing is."""

from __future__ import annotations

import json
import traceback

import pytest
from hypothesis import strategies as st

from fsh.core import cookies, sites, sources
from fsh.core.cookies import Cookie, choose, read
from fsh.core.output import CliError
from logic.every import every

NOW = 1_800_000_000.0
DAY = 86400.0
SITE = sites.of_entry(sources.entries()["invented"])
X = sites.of_entry(sources.entries()["x"])
SECRET = "PLANTED-c3VwZXI/c2VjcmV0"


def cookie(host: str = "invented.localhost", name: str = "sid", end: float | None = NOW + DAY, value: str = SECRET, **more: object) -> Cookie:
    return Cookie(host, False, "/", True, False, "", end, name, value)._replace(**more)


def line(host: str = "invented.localhost", name: str = "sid", end: object = int(NOW + DAY), value: str = SECRET, below: str = "FALSE", path: str = "/", secure: str = "TRUE", http: str = "") -> str:
    return "\t".join((http + host, below, path, secure, str(end), name, value)) + "\n"


def stored(text: str, site: sites.Site = SITE) -> list[str]:
    return [f"{c.name}@{c.host}" for c in choose(read(text.encode()), site, NOW).taken]


# --- IMP-R1 -----------------------------------------------------------------------------------------------

LABEL = st.sampled_from(["x", "com", "api", "notx", "example", "twitter", "co", "x-com", "xn--x", "www", "t", "X", "Com", "ｘ", "x\u200b", "127", "0", "1", ""])
HOST = st.lists(LABEL, min_size=1, max_size=4).map(".".join)


@every(st.tuples(st.sampled_from(["", ".", "..", " "]), HOST, st.sampled_from(["", ".", "..", ":443", "/", "\u0000"])),
       ("", "x.com", ""), (".", "x.com", ""), ("", "api.x.com", ""), ("", "X.CoM", ""), ("", "x.com", "."), (".", "com", ""), ("", "notx.com", ""), ("", "x.com.example", ""), ("", "twitter.com", ""), ("", "x.com", ":443"), ("", "127.0.0.1", ""))
def test_imp_r1_only_the_hosts_of_the_site_and_names_below(before, host, after):
    text = before + host + after
    labels = text.strip().removeprefix(".").removesuffix(".").casefold().replace("ｘ", "x").split(".")
    belongs = labels[-2:] == ["x", "com"] and all(labels) and all(p.isascii() for p in text.split("."))
    raw = json.dumps([{"domain": text, "name": "auth_token", "value": SECRET, "expirationDate": NOW + DAY}, {"domain": "x.com", "name": "ct0", "value": "v", "expirationDate": NOW + DAY},
                      {"domain": "x.com", "name": "auth_token", "path": "/other", "value": "v", "expirationDate": NOW + DAY}])
    taken = [c for c in choose(read(raw.encode()), X, NOW).taken if c.value == SECRET]
    if not belongs and taken and any(not p.isascii() for p in text):  # a name in other letters is the same name only when IDNA says so
        belongs = sources.host_name(text.strip().removeprefix(".")).endswith("x.com")
    assert bool(taken) == belongs, f"IMP-R1: a cookie of {text!r}, expected {'taken' if belongs else 'left out'}, got {'taken' if taken else 'left out'}"
    for c in taken:
        assert sources.names(c.host, "x.com")


def test_imp_r1_an_export_of_a_whole_browser():
    """Cookies of other sites, of a public ending, and of the hosts in `also`, which give the site only its pictures."""
    site, hosts = SITE._replace(also=("pictures.localhost",)), ["invented.localhost", ".invented.localhost", "a.invented.localhost", "localhost", "notinvented.localhost", "invented.localhost.example", "bank.example", "com", "10.0.0.1", "pictures.localhost"]
    got = choose(read("".join(line(h, "sid" if i < 3 else f"c{i}", value=f"v{i}") for i, h in enumerate(hosts)).encode()), site, NOW)
    assert {c.host for c in got.taken} == {"invented.localhost", "a.invented.localhost"} and got.left_out == len(hosts) - 3


# --- the forms of an export -------------------------------------------------------------------------------

def test_both_forms_give_the_same_cookies():
    text = "# Netscape HTTP Cookie File\n\n" + line(http="#HttpOnly_", below="TRUE", host=".invented.localhost") + line(name="lang", value="") + "# a comment\r\n" + line(name="last", end=0).rstrip("\n")
    listed = [{"domain": ".invented.localhost", "hostOnly": False, "name": "sid", "value": SECRET, "path": "/", "secure": True, "httpOnly": True, "sameSite": "no_restriction", "expirationDate": NOW + DAY + 0.5, "storeId": "0"},
              {"domain": "invented.localhost", "name": "lang", "value": "", "secure": True, "expires": NOW + DAY}, {"domain": "invented.localhost", "name": "last", "value": SECRET, "secure": True, "session": True}]
    a, b = read(text.encode()).cookies, read(("\ufeff" + json.dumps(listed)).encode()).cookies
    assert [c._replace(end=None, same_site="") for c in a] == [c._replace(end=None, same_site="") for c in b]
    assert [c.end for c in a] == [NOW + DAY, NOW + DAY, None] and a[0].http_only and a[0].below and not a[1].below and b[0].same_site == "None"
    assert read(line().rstrip("\n").replace(f"\t{SECRET}", "").encode()).cookies[0].value == ""  # the last tab was cut off


@pytest.mark.parametrize(("said", "end"), [(NOW, NOW), (str(int(NOW)), NOW), (NOW * 1000, NOW), (NOW * 1e6, NOW), (NOW + 0.25, NOW + 0.25), (0, None), (-1, None), ("0", None), ("", None), (None, None), (False, None), (-5, -5.0), (1e10, 1e10), (float("inf"), float("inf")),
                                          (10 ** 400, float("inf")), (253402300799, 253402300.799)])
def test_the_end_of_a_cookie(said, end):
    assert cookies.end_of(said, "cookie 1") == end


@pytest.mark.parametrize("said", [True, "tomorrow", "nan", float("nan"), [], {}])
def test_an_end_that_is_no_number(said):
    with pytest.raises(CliError, match="cookie 1: its end is not a number"):
        cookies.end_of(said, "cookie 1")


def test_what_the_browser_gets():
    site = SITE._replace(session=("sid",))
    c = choose(read(line(below="TRUE").encode()), site, NOW).taken[0]
    assert c.http_only  # it is a cookie of the login
    assert c.for_browser() == {"name": "sid", "value": SECRET, "domain": ".invented.localhost", "path": "/", "secure": True, "httpOnly": True, "expires": NOW + DAY}
    for same, want in {"lax": "Lax", "Strict": "Strict", "no_restriction": "None", "None": "None", "unspecified": "", None: "", "whatever": ""}.items():
        got = read(json.dumps([{"domain": "a.example", "name": "a", "value": "b", "sameSite": same}]).encode()).cookies[0]
        assert got.same_site == want and ("sameSite" in got.for_browser()) == bool(want)
    for name, change, good in [("__Host-a", {}, True), ("__Host-a", {"path": "/x"}, False), ("__Host-a", {"secure": False}, False), ("__Host-a", {"below": True}, False), ("__Secure-a", {"below": True}, True), ("__Secure-a", {"secure": False}, False)]:
        assert cookies.fits(cookie(name=name, **change)) == good


# --- IMP-R3: 15 broken files ------------------------------------------------------------------------------

BROKEN = {
    "empty": b"", "only comments": b"# Netscape HTTP Cookie File\n\n", "a header line": f"Cookie: sid={SECRET}; a=b".encode(), "a header line without its name": f"sid={SECRET}; auth={SECRET}\n".encode(),
    "a field is missing": f"invented.localhost\tFALSE\t/\tTRUE\t{SECRET}\n".encode(), "a field too many": (line().rstrip("\n") + f"\t{SECRET}\n").encode(), "spaces for tabs": line().replace("\t", " ").encode(),
    "neither TRUE nor FALSE": line(below=SECRET).encode(), "an end that is no number": line(end=SECRET).encode(), "a sign that no cookie has": line(value=SECRET + "\x07").encode(),
    "JSON that is cut off": f'[{{"domain": "invented.localhost", "name": "sid", "value": "{SECRET}'.encode(), "JSON that is no list": json.dumps({"sid": SECRET}).encode(),
    "JSON with something else in it": json.dumps([SECRET]).encode(), "JSON without a host": json.dumps([{"name": "sid", "value": SECRET}]).encode(), "not UTF-8": line().encode() + b"\xff\xfe" + SECRET.encode("utf-16"),
    "too large": line().encode() * (cookies.SIZE // len(line()) + 1), "JSON as deep as it goes": b"[" * 100_000, "a value that is a list": json.dumps([{"domain": "a.example", "name": "sid", "value": [SECRET]}]).encode(),
}


@pytest.mark.parametrize("name", BROKEN)
def test_imp_r3_an_error_says_where_and_quotes_nothing(name):
    with pytest.raises(CliError) as e:
        read(BROKEN[name])
    told = f"{e.value.message} {e.value.hint} {e.value!r} {e.value.args} {e.value.__cause__!r}" + "".join(traceback.format_exception(e.value, chain=not e.value.__suppress_context__))
    assert e.value.code == "VALIDATION_ERROR" and "the export cannot be read" in e.value.message
    assert not any(part in told for part in (SECRET, "PLANTED", "c2VjcmV0")), f"IMP-R3: {name}: the error quotes what was read"


def test_imp_r3_nothing_that_can_be_printed_shows_a_value():
    found = read((line() + line("bank.example", "b")).encode())
    choice = choose(found, SITE, NOW)
    for thing in (found, choice, found.cookies, choice.taken, found.cookies[0], [found.cookies[0]], {"a": choice}):
        assert "PLANTED" not in f"{thing} {thing!r}"
    for text in (line(end=1), line("bank.example"), line(name="other")):
        with pytest.raises(CliError) as e:
            choose(read(text.encode()), SITE, NOW)
        assert "PLANTED" not in f"{e.value!r} {e.value.hint}"


# --- IMP-R4 -----------------------------------------------------------------------------------------------

ENDS = st.sampled_from([NOW - 1, NOW, NOW + 0.001, NOW + 1, NOW + 3600, NOW + 500 * DAY, 1.0, None])
LISTS = st.lists(st.tuples(st.sampled_from(["sid", "sid2", "lang"]), ENDS, st.sampled_from(["v", ""]), st.sampled_from(["invented.localhost", "notinvented.localhost"])), max_size=6)


@every(st.tuples(LISTS, st.sampled_from([("sid",), ("sid", "sid2"), ()])), ([("sid", NOW + 3600, "v", "invented.localhost")], ("sid",)), ([("sid", NOW - 1, "v", "invented.localhost")], ("sid",)))
def test_imp_r4_without_a_living_login_cookie_nothing_is_taken(those, session):
    site = SITE._replace(session=session)
    found = cookies.Found(tuple(cookie(host, name, end, value) for name, end, value, host in those), 0)
    last = {name: value for name, end, value, host in those if host == "invented.localhost" and (end is None or end > NOW)}  # of two with one name the later one counts
    good = all(last.get(name) for name in session) and bool(last)
    try:
        choice = choose(found, site, NOW)
    except CliError as e:
        assert not good and e.code == "LOGIN_REQUIRED", f"IMP-R4: {those}, login {session}: expected it to be taken, got {e.message}"
        return
    assert good, f"IMP-R4: {those}, login {session}: expected a refusal, got {len(choice.taken)} cookies"
    assert all(c.end is not None and NOW < c.end <= NOW + 400 * DAY for c in choice.taken) and choice.until > NOW
    assert len(choice.taken) == len(last) and choice.left_out == sum(h != "invented.localhost" for *_, h in those)
    if session:
        assert choice.until == min(c.end for c in choice.taken if c.name in session)
