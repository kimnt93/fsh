"""`fsh person …`: people, their names, links, pictures and appearances."""

from __future__ import annotations

import argparse
import sys

from fsh.commands._call import Call, Leaves
from fsh.core import evidence, person_merge, persons
from fsh.core.output import CliError, Result


def _by(call: Call) -> str:
    """Who calls: "owner" only from a terminal, where the command then asks for a typed word, as `fsh review decide` and `fsh site on` check it."""
    return "owner" if call.args.by != "agent" and sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty() else "agent"


def _who_removes(call: Call, word: str, before: str) -> str:
    """PPL-R10: only the owner takes away what ties a person. An agent needs a run, and is told what to do instead."""
    if (by := _by(call)) == "owner":
        from fsh.commands.site import typed
        typed(word, f"You decide as the owner: {before}")
    else:
        call.run_id()
    return by


def candidates(call: Call) -> Result:
    a = call.args
    if not (a.name or a.handle):
        raise CliError("USAGE", "give --name and/or --handle")
    return Result({"candidates": persons.candidates(call.conn(), a.name, a.handle, a.platform, a.context, a.content)})


def upsert(call: Call) -> Result:
    """The owner is asked only when the data tie somebody to a known person (PPL-R11); any other call is the same in a terminal and out of it."""
    conn, run, update = call.conn(), call.run_id(), call.args.update
    items, many = call.json_items(call.args.file)
    try:
        res = persons.upsert_all(conn, items, run, update)
    except persons.Tied as e:
        if _by(call) != "owner":
            raise
        from fsh.commands.site import typed
        them = "\n".join(str(d["problem"]) for d in e.details or [])
        typed(e.ties[0][1], f"The data tie what you store to people who have a record:\n{them}\nYou decide as the owner: each of them is somebody else{' all the same' if update else ', and gets a record of their own'}.")
        res = persons.upsert_all(conn, items, run, update, "owner", e.ties)
    return Result({"persons": res} if many else res[0])


def match(call: Call) -> Result:
    a, run = call.args, call.run_id()
    if (a.content is None) == (a.file is None):
        raise CliError("USAGE", "give --content or --file")
    given = call.json_items(a.file)[0] if a.file else None
    found = persons.match(call.conn(), run, a.content, given, a.create)
    return Result({"mentions": found, "counts": {s: n for s in ("linked", "review", "new", "no_person") if (n := sum(m["status"] == s for m in found))}})


def alias_add(call: Call) -> Result:
    a, run = call.args, call.run_id()
    return Result(persons.alias_add(call.conn(), a.person, a.alias, a.platform or "", run, a.reason, a.quote, a.within, a.ground))


def link_add(call: Call) -> Result:
    run = call.run_id()
    items, _ = call.json_items(call.args.file)
    res = [persons.link_add(call.conn(), {**l, "person_id": l.get("person_id") or call.args.person}, run) for l in items]
    return Result({"links": res})


def link_list(call: Call) -> Result:
    return Result({"person_id": call.args.person, "links": persons.link_list(call.conn(), call.args.person, call.args.all)})


def appearance_add(call: Call) -> Result:
    run = call.run_id()
    items, many = call.json_items(call.args.file)
    res = [persons.add_appearance(call.conn(), p, run) for p in items]
    return Result({"appearances": res} if many else res[0])


def link_remove(call: Call) -> Result:
    a = call.args
    by = _who_removes(call, a.person, f"the link {a.url} of {a.person} goes, and what it proved with it.")
    return Result(persons.link_remove(call.conn(), a.person, a.url, by))


def alias_remove(call: Call) -> Result:
    a = call.args
    by = _who_removes(call, a.person, f"{f'the account {a.alias} on {a.platform}' if a.platform else f'the name {a.alias}'} of {a.person} goes.")
    return Result(persons.alias_remove(call.conn(), a.person, a.alias, a.platform or "", by))


def appearance_list(call: Call) -> Result:
    return Result({"person_id": call.args.person, "appearances": persons.appearance_list(call.conn(), call.args.person, call.args.limit)})


def appearance_remove(call: Call) -> Result:
    by = _who_removes(call, str(call.args.id), f"appearance {call.args.id} goes: the text or source is no longer tied to this person.")
    return Result(persons.appearance_remove(call.conn(), call.args.id, by))


def remove(call: Call) -> Result:
    a = call.args
    by = _who_removes(call, a.id, f"the record of {a.id} goes, with its names, accounts, links and appearances. Nothing takes that back.")
    return Result(persons.remove(call.conn(), a.id, a.reason, by))


def classes(call: Call) -> Result:
    from fsh.core import classes as static
    return Result({"classes": static.with_counts(call.conn()), "note": "static list; a person that fits none is `other`"})


def coverage(call: Call) -> Result:
    return Result(persons.coverage(call.conn(), call.args.id))


def get(call: Call) -> Result:
    return Result(persons.get(call.conn(), call.args.id, call.args.blind))


def list_(call: Call) -> Result:
    a = call.args
    key = "needs_review" if a.needs_review else "persons"
    return Result({key: persons.list_persons(call.conn(), a.needs_review, a.limit, a.profession, a.search, a.no_cards, a.no_sources, a.missing, a.sort)})


def cards(call: Call) -> Result:
    return Result(persons.person_cards(call.conn(), call.args.id, call.args.category, call.args.short, call.ctx.now))


def avatar_add(call: Call) -> Result:
    a, run = call.args, call.run_id()
    return Result(persons.image_add(call.conn(), a.person, run, url=a.url, file=a.file, kind=a.kind, platform=a.platform, primary=True if a.primary else None))


def avatar_fetch(call: Call) -> Result:
    run = call.run_id()
    return Result(persons.image_fetch(call.conn(), call.args.person, run))


def avatar_list(call: Call) -> Result:
    return Result({"images": persons.image_list(call.conn(), call.args.person)})


def merge(call: Call) -> Result:
    """By a human only when it is typed in a terminal, as `fsh review decide` and `fsh site on` check it (MRG-R5)."""
    a = call.args
    if (a.undo is None) == (a.src is None and a.dst is None) or a.undo is None and not (a.src and a.dst):
        raise CliError("USAGE", "give --from and --into, or --undo with the number of a merge")
    conn = call.conn()
    by = _by(call)
    if by == "owner":
        from fsh.commands.site import typed
        if a.undo is None:
            typed(a.src, f"You decide as the owner: {a.src} is {a.dst}.\nEverything of {a.src} becomes a part of {a.dst}. `fsh person merge --undo` takes it back.")
        else:
            typed(str(a.undo), f"You decide as the owner: merge {a.undo} is taken back.\nEvery row that it moved goes back.")
    run = call.run_id() if by == "agent" else call.given_run()
    return Result(person_merge.merge(conn, a.src, a.dst, run, by) if a.undo is None else person_merge.undo(conn, a.undo, run, by))


def merges(call: Call) -> Result:
    if call.args.limit < 1:
        raise CliError("USAGE", "--limit starts at 1")
    return Result({"merges": person_merge.merges(call.conn(), call.args.person, call.args.limit)})


def _by_agent(p: argparse.ArgumentParser) -> None:
    p.add_argument("--by", choices=["agent"], help="in a terminal: an agent asks this, not the user")


def add(g: Leaves) -> None:
    p = g.leaf("candidates", candidates)
    p.add_argument("--name")
    p.add_argument("--handle")
    p.add_argument("--platform")
    p.add_argument("--context")
    p.add_argument("--content", help="content id: its source owner counts as a signal")
    p = g.leaf("match", match, "link the people a text names: with proof at once, the rest into the review list")
    p.add_argument("--content", help="match again whom this content names")
    p.add_argument("--file", help="JSON: one mention or a list, whom you read or heard in a text: {content_id, role, name?, platform?, account_id?, handle?, affiliation?, registry?, links?, seq?}")
    p.add_argument("--create", action="store_true", help="make a record for everybody for whom there is neither proof nor a hint")
    p = g.leaf("upsert", upsert, "store a person; the same name gets a record of its own, the same proof does not; tied to a known person: only the user, in a terminal")
    p.add_argument("--file", required=True)
    p.add_argument("--update", action="store_true", help="complete the record with this id")
    _by_agent(p)
    alias = g.group("alias", "alias commands")
    p = alias.leaf("add", alias_add, None)
    p.add_argument("--person", required=True)
    p.add_argument("--alias", required=True)
    p.add_argument("--platform", help="the alias is an account: without proof it waits in the review list, and the user decides")
    p.add_argument("--reason", help="why it is theirs")
    p.add_argument("--quote", help="the words that say so, from the question or from the text that --in names; with a reason and a ground this is your proposal to the user")
    p.add_argument("--ground", choices=evidence.GROUNDS["same"], help="what settles it: a word of `references/review.md` of the skill person-matcher")
    p.add_argument("--in", dest="within", help="the content id of that text")
    p = alias.leaf("remove", alias_remove, "take a name away; an account (--platform) only the user removes, in a terminal")
    p.add_argument("--person", required=True)
    p.add_argument("--alias", required=True)
    p.add_argument("--platform")
    _by_agent(p)
    appearance = g.group("appearance", "appearance commands")
    p = appearance.leaf("add", appearance_add, None)
    p.add_argument("--file", required=True, help="JSON: one appearance or a list; each {person_id, content_id or source_id, role, match_confidence?, match_status?, evidence?, quote?, quote_in?, ground?}; without proof it waits in the review list; with evidence, quote and ground it is your proposal to the user")
    p = appearance.leaf("list", appearance_list, None)
    p.add_argument("--person", required=True)
    p.add_argument("--limit", type=int, default=200)
    p = appearance.leaf("remove", appearance_remove, "only the user, in a terminal: delete an appearance")
    p.add_argument("id", type=int)
    _by_agent(p)
    link = g.group("link", "websites, social accounts, newsletters, papers of a person (specs/16)")
    p = link.leaf("add", link_add, None)
    p.add_argument("--file", required=True, help="JSON: one link or a list; each {person_id?, url, kind, platform?, handle?, label?, confidence?, match_status?, evidence, quote?, quote_in?, ground?}; without proof it waits in the review list; with quote and ground it is your proposal to the user")
    p.add_argument("--person", help="default person_id for links in the file that have none")
    p = link.leaf("list", link_list, None)
    p.add_argument("--person", required=True)
    p.add_argument("--all", action="store_true", help="include rejected links")
    p = link.leaf("remove", link_remove, "only the user, in a terminal: delete a link (an agent adds it as rejected instead, with a reason)")
    p.add_argument("--person", required=True)
    p.add_argument("--url", required=True)
    _by_agent(p)
    p = g.leaf("get", get)
    p.add_argument("id")
    p.add_argument("--blind", action="store_true", help="without the reason and the confidence of an appearance or a link that is still in question, as the user sees it before they have answered")
    p = g.leaf("list", list_)
    p.add_argument("--needs-review", action="store_true")
    p.add_argument("--profession", "--class", dest="profession", help="only this class (see `kb person classes`; unknown people are `other`)")
    p.add_argument("--search", help="text in name, moniker, affiliation, fields or id")
    p.add_argument("--no-cards", action="store_true", help="people without an active card")
    p.add_argument("--no-sources", action="store_true", help="people without a linked source")
    p.add_argument("--missing", help="people missing a field: bio, affiliation, domains, homepage, relevance, moniker, avatar, links")
    p.add_argument("--sort", choices=["cards", "name", "sources", "recent"], default="cards")
    p.add_argument("--limit", type=int, default=100)
    p = g.leaf("classes", classes, "the static classification with counts")
    p = g.leaf("coverage", coverage, "what we hold about one person and what is missing (the agent's to-do)")
    p.add_argument("id")
    p = g.leaf("remove", remove, "delete a person created by mistake (refused when cited; merge instead); one with a link, an account, an appearance or an id only the user removes, in a terminal")
    p.add_argument("id")
    p.add_argument("--reason", required=True)
    _by_agent(p)
    p = g.leaf("cards", cards)
    p.add_argument("id")
    p.add_argument("--category")
    p.add_argument("--short", action="store_true", help="each card with its claim, its support today and the side of this person, without the quotes")
    avatar = g.group("avatar", "pictures of a person (specs/12-person-images.md)")
    p = avatar.leaf("add", avatar_add, None)
    p.add_argument("--person", required=True)
    p.add_argument("--url")
    p.add_argument("--file")
    p.add_argument("--kind", default="avatar", choices=["avatar", "banner", "photo", "logo"])
    p.add_argument("--platform")
    p.add_argument("--primary", action="store_true", help="make it the person's main picture even if one exists")
    p = avatar.leaf("fetch", avatar_fetch, None)
    p.add_argument("--person", required=True)
    p = avatar.leaf("list", avatar_list, None)
    p.add_argument("--person", required=True)
    p = g.leaf("merge", merge, "two records of one person become one: an agent needs proof, only the user in a terminal does it without; --undo takes it back exactly")
    p.add_argument("--from", dest="src", help="the record that ends")
    p.add_argument("--into", dest="dst", help="the record that stays")
    p.add_argument("--undo", type=int, metavar="NUMBER", help="take this merge back: every row that it moved, and nothing that came later")
    p.add_argument("--by", choices=["agent"], help="for an agent that works in a terminal: the decision is not the owner's")
    p = g.leaf("merges", merges, "the merges with their numbers, newest first")
    p.add_argument("--person", help="only those of this person")
    p.add_argument("--limit", type=int, default=50)
