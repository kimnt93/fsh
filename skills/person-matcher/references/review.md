# How to review: whom does a text mean?

A question holds a `mention` (one person, firm or channel, as a source names it), sometimes `text` (the title and the words around the name), and
`candidates` (people we know, best hints first). Say whom the mention means, from what the question shows.

**Two people can have one name, also at one employer and in one field.** So a name, or a name with an employer, never settles who it is. A wrong link puts the
words of one person into the mouth of another; an open question costs the owner half a minute. `owner` is a right answer, not a failure.

## First: who says it?

| Who says it | What it is worth |
|---|---|
| a page that is known to be the candidate's (`known.pages`), by the accounts it links to (`links_to`) | it settles it: only the candidate writes there |
| the source: the paper, the show, the publisher (the mention has no `platform`), by name, employer, unit, place, field, links and the words in `text` | it settles it when it fits one candidate and nobody else with a fitting name |
| the account about itself (the mention has a `platform`): name, employer, handle, its own links, its posts | nothing, neither for nor against a candidate: anybody can write that. One exception: a name that does not fit (`name` below) |

## What settles it: give the ground

**`same`** needs one of these, and nothing that speaks against it:

- `page`: a page of the candidate links to this very account. Also when the account has the name of a firm or a show, if that is the candidate's own. If it is
  the account of an employer: `owner`.
- `link`: the source, not the account itself, links to a page or an account of the candidate.
- `detail`: the source says something narrower than the employer or a broad field, it is known of this candidate, and of no other one with a fitting name: the
  unit, the desk, the place, a show, a co-author, a field in which few people work, the name in its own script.
- `id`: the same OpenAlex author id and a fitting name; or the same account, ORCID iD or company number, when the question shows the plain reason for what speaks
  against it, such as a new surname. What an account says about itself is no such reason. Without a reason: `owner`.

**`new`** needs one of these for every candidate. If they differ, give the one for the first candidate:

- `name`: the names do not fit: another first name, another middle initial, another suffix (Jr., III), other characters in their own script. This holds for the name
  of an account, too. A short form or a missing part is no other name.
- `other-id`: an own ORCID iD or company number that is not the known one, and no other id of the two agrees. Another OpenAlex id alone says nothing.
- `not-true`: the source says something that cannot be true of the candidate: another job, another time, a field far away, whatever the employer; or it says itself
  that it is somebody else. Another employer alone settles nothing: people change jobs. A hobby settles nothing either.

**`no-person`** needs one of these:

- `company`: a firm, a fund, a newspaper, a show as such. No page of a candidate and this account link to each other in either direction, and its name stands neither
  in a known account nor in `seen_with` of a candidate.
- `parody`: it says itself that it is a parody, a fan, an archive or a bot.

**`owner`**: everything else. That holds for a name alone, a name with an employer, a short form or an initial with nothing more, the same handle on another platform,
an account that links to a page which does not link back, a broad field such as economics, banks or trading, a detail that fits two candidates, and two details that
point to different ones.

A missing field says nothing. Look at each candidate, not only at the first; the points order the list and do not decide.

## The answer

One entry for each question, as `fsh review decide --file` takes it: `{"id": 1234, "as": "same", "person": "c1", "ground": "detail", "quote": "…", "reason": "…"}`

`as` is `same`, `new`, `no-person` or `owner`. `person` is the `who` of the candidate and stands only with `same`. `ground` is one of the words above; leave it out with `owner`.
`quote`: the words of the question that settle it, copied exactly; leave it out with `owner`. `reason`: at most 15 words; with `owner` say what is missing.

A question about one appearance or one link (`about`) also takes `not-same`: it is not the person whom it names. `person` is then that person, and `ground` one of those of `new`.
