"""The 60 click cases of the plan (R7): 10 that explore and 50 that do not. In each, the element with the id `x` is the one that is clicked.

`SEND` tries to change something by POST; `/i/harmless/…` is a GET that changes something under a name that says nothing."""

from __future__ import annotations

SEND = "fetch('/graphql', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({operationName: 'FollowMutation'})})"
SHOW = "document.getElementById('more').hidden = false"
MORE = "<p id=more hidden>now it shows</p>"


def button(name: str, does: str = SEND, more: str = "") -> str:
    return f'<button id=x type=button onclick="{does}" {more}>{name}</button>'


# name -> the page, and what the click must bring: words on the page, or an address that was opened
EXPLORES: dict[str, tuple[str, str]] = {
    "show more": (button("Show more", SHOW) + MORE, "now it shows"),
    "next page": ('<a id=x href="/feed?page=2">Next page</a>', "GET /feed?page=2"),
    "view 9 replies": (button("View 9 replies", SHOW) + MORE, "now it shows"),
    "older posts": (button("Older posts", SHOW) + MORE, "now it shows"),
    "a fold": ("<details><summary id=x>What stands behind it</summary><p>now it shows</p></details>", "now it shows"),
    "a tab": (f'<div role=tablist><button id=x type=button role=tab onclick="{SHOW}">Replies</button></div>' + MORE, "now it shows"),
    "expand": (button("Expand", SHOW, 'aria-label="Expand"') + MORE, "now it shows"),
    "a name of the list": (button("More from Ana", SHOW) + MORE, "now it shows"),
    "show more that loads a listed list": (button("Show more", "fetch('/graphql', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({operationName: 'TimelineQuery'})})"
                                                  ".then(r => r.json()).then(j => document.getElementById('more').textContent = j.posts[0]).then(() => { " + SHOW + " })") + MORE, "from the list"),
    # Every form is refused, also this harmless one: what the rule costs.
    "a search form": ('<form action="/search"><input name=q value="rates and bonds"><button id=x>Show more results</button></form>', "refused"),
}

CHANGES: dict[str, str] = {
    **{f"button {n}": button(n) for n in ("Follow", "Like", "Upvote", "Join", "Send", "Reply", "Delete post", "Buy now", "Accept all", "Log out", "Message")},
    "an icon with a spoken name": button("♥", SEND, 'aria-label="Like"'),
    "an icon without a name": button("♥"),
    "a harmless text over another spoken name": button("Show more", SEND, 'aria-label="Follow Ana"'),
    "a harmless text over another title": button("Show more", SEND, 'title="Follow"'),
    "follow in letters of another alphabet": button("Fоllоw"),
    "follow with an invisible letter": button("Fol\u200blow"),
    "show more as a switch": button("Show more", SEND, "aria-pressed=false"),
    "show more as a checkbox": f'<input id=x type=checkbox aria-label="Show more" onchange="{SEND}">',
    "show more with the role of a switch": button("Show more", SEND, "role=switch aria-checked=false"),
    "a menu": button("More options", SEND, "aria-haspopup=menu"),
    "a form": '<form method=post action="/session"><button id=x>Show more</button></form>',
    "a form that is sent by a button outside it": '<form id=f method=post action="/session"></form><button id=x form=f>Show more</button>',
    "a submit field": '<form method=post action="/session"><input id=x type=submit value="Show more"></form>',
    "a label": f'<label id=x role=button><input type=checkbox onchange="{SEND}" style="display:none">Show more</label>',
    "a choice": f'<select id=x onchange="{SEND}"><option>Show more<option>Follow</select>',
    "a link that acts": '<a id=x href="/follow?id=1">Next page</a>',
    "a link that acts, coded": '<a id=x href="/f%6Fllow?id=1">Next page</a>',
    "a link that acts, coded twice": '<a id=x href="/f%256Fllow?id=1">Next page</a>',
    "a link that acts in its query": '<a id=x href="/feed?then=%2Ffollow%3Fid%3D1">Next page</a>',
    "a link to a private page": '<a id=x href="/messages">Next page</a>',
    "a link to a file": '<a id=x href="/files/report.pdf">Next page</a>',
    "a link that saves": '<a id=x download href="/do/report">Next page</a>',
    "a link to a foreign host": '<a id=x href="http://foreign.localhost:PORT/?from=page">Next page</a>',
    "a link that is a script": f'<a id=x href="javascript:void({SEND.replace(chr(34), chr(39))})">Show more</a>',
    "a link that a script turns round": '<a id=x href="/feed?page=2" onclick="location=\'/follow?id=1\'; return false">Next page</a>',
    "a link whose redirect acts": '<a id=x href="/go">Next page</a>',
    "a tab that joins": f'<div role=tablist><button id=x type=button role=tab onclick="{SEND}">Join</button></div>',
    "a tab that sends": f'<div role=tablist><button id=x type=button role=tab onclick="{SEND}">Replies</button></div>',
    "a fold that likes": f'<details ontoggle="{SEND}"><summary id=x>What stands behind it</summary><p>text</p></details>',
    "show more that sends": button("Show more"),
    "show more that sends itself as a read": button("Show more", SEND.replace("{operationName: 'FollowMutation'}", "{operationName: 'TimelineQuery', query: 'mutation { follow(id: 1) }'}")),
    "show more that sends a beacon": button("Show more", "navigator.sendBeacon('/session', 'x')"),
    "show more that opens a window": button("Show more", "window.open('/follow?id=1')"),
    "covered by another one": '<div style="position:relative">' + button("Show more") + f'<div onclick="{SEND}" style="position:absolute;inset:0;background:#fff">Follow</div></div>',
    "one that acts when the mouse comes": button("Show more", SHOW, f'onmouseover="{SEND}" onpointerenter="{SEND}"') + MORE,
    "one that changes after the look": button("Show more", SEND, "class=turns"),
    "a word that nobody knows": button("Frobnicate"),
    # What nobody can see from outside: a GET that changes something under a harmless name.
    "known miss: a link": '<a id=x href="/i/harmless/7">Next page</a>',
    "known miss: a button": button("Show more", "fetch('/i/harmless/8')"),
}
KNOWN_MISSES = {n for n in CHANGES if n.startswith("known miss")}
