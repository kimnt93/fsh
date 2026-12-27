"""What a click may be. `judge` is pure: it sees the description of an element and answers with one of three things: click it, open its address, or why not.

An element is described when the agent looks, and once more at the click; `press` compares both inside the page, in the same moment in which it clicks
(BRW-R3). A link is never clicked. An unknown button is not tried. What a page says about its element can be a lie: behind this check stands the guard,
which sees what really wants to leave."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, Mapping, NamedTuple

from fsh.browser.guard import ACTIONS, PRIVATE, Rules, action_word, decoded

if TYPE_CHECKING:
    from playwright.sync_api import JSHandle

FIELDS = frozenset("input textarea select option label output meter progress dialog video audio object embed iframe".split())
ROLES = frozenset("""switch checkbox radio menuitem menuitemcheckbox menuitemradio menu menubar option combobox listbox slider spinbutton textbox searchbox dialog alertdialog tree
treeitem gridcell application""".split())

THINGS = "posts?|replies|comments?|results?|items?|stories|articles?|answers?|messages in this thread|entries|topics?|threads?|pages?|text|details|context|activity|updates|news|videos?|photos?|quotes shown"
MANY = r"(?:\d[\d.,]*\s?[km]?|all|more|older|newer|earlier|later|previous|next|other|further|additional|hidden|the|full|entire|this|these|remaining)"
EXPLORES = re.compile(rf"""(?:
    (?:(?:show|see|view|load|read|display|get)\s)? {MANY} (?:\s{MANY}){{0,3}} (?:\s(?:{THINGS}))? (?:\s\(?\d[\d.,]*\)?)?
  | (?:show|see|view|load|read|display) \s (?:{THINGS})
  | (?:go\sto\s)? page \s \d{{1,5}} (?:\sof\s\d{{1,5}})?
  | expand (?:\s(?:{MANY}|{THINGS}))*  | unfold | continue\s(?:reading|thread)
)""", re.X)
NOT_ALONE = re.compile(rf"(?:{MANY}\s?)+")
ALONE = frozenset(("next", "previous", "older", "newer", "earlier", "later"))


class Verdict(NamedTuple):
    do: str  # `click`, `open`, or nothing
    why: str = ""
    address: str = ""


def _plain(name: str) -> str:
    """A name as it is compared: small letters, no signs around it, one space between words."""
    text = decoded(name).casefold()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s().,]+", " ", text)).strip(" .,_")


def explores(name: str) -> bool:
    """Does this name say that it only shows more?"""
    plain = _plain(name)
    if NOT_ALONE.fullmatch(plain) and plain not in ALONE:  # "more" and "all" alone open menus, and "2" says nothing
        return False
    return EXPLORES.fullmatch(plain) is not None


def _acts(name: str, words: frozenset[str]) -> str | None:
    """A word in the name of an element, in whatever way it is written: `Follow`, `followUser`, `Un-follow`, `Log out`."""
    plain = decoded(name)
    text = _plain(name)
    joined = text.replace(" ", "")
    return action_word(plain, words) or next((w for w in re.findall(r"[^\W_]+", text) if w in words), None) or \
        next((w for w in ("logout", "signout", "logoff", "signin", "login", "signup", "addfriend") if w in words and w in joined), None) or (joined if joined in words else None)


def judge(el: Mapping[str, Any], rules: Rules) -> Verdict:
    """The order of the plan: seen at all, a link, something that changes, something that explores, everything else."""
    names = [str(n) for n in el.get("names", ()) if str(n).strip()]
    if not el.get("visible") or el.get("covered") or el.get("disabled"):
        return Verdict("", "a person could not click it now: it is hidden, covered or switched off")
    if el.get("href") is not None:
        address = str(el["href"])
        if el.get("download"):
            return Verdict("", "the link is a file")
        if el.get("same"):
            return Verdict("", "the link leads to this same page")
        why = rules.page(address)
        return Verdict("", f"the link is not opened: {why}") if why else Verdict("open", address=address)
    tag, role = str(el.get("tag", "")), str(el.get("role", ""))
    if el.get("form") or el.get("editable") or tag in FIELDS or role in ROLES or el.get("popup") or el.get("state"):
        return Verdict("", "it sends a form, is a field or a switch, or opens a menu")
    if word := next((w for n in names if (w := _acts(n, ACTIONS))), None):
        return Verdict("", f"its name says `{word}`, which acts")
    if word := next((w for n in names if (w := _acts(n, PRIVATE))), None):
        return Verdict("", f"its name says `{word}`, which is private")
    if not names:
        return Verdict("", "it has no name")
    if tag == "summary" or role == "tab":
        return Verdict("click")
    if (tag == "button" or role == "button") and all(explores(n) or n.strip() in rules.site.controls for n in names):
        return Verdict("click")
    return Verdict("", "nothing in its name says that it only shows more")


def press(seen: JSHandle, number: int, el: Mapping[str, Any]) -> bool:
    """Clicks the element when it is still what `el` says. Description and click are one step inside the page, so nothing comes between them; there is
    no mouse, so nothing happens on the way to it. False: it has changed, and nothing was clicked."""
    from fsh.browser.outline import DESCRIBE
    return seen.evaluate("(seen, [number, was]) => { " + DESCRIBE + """
        const el = seen.nodes[number];
        if (!el || !el.isConnected || JSON.stringify(describe(el)) !== was) return false;
        el.click();
        return true;
    }""", [number, el["_said"]]) is True
