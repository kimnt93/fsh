# Who said it: three sets for linking a text to the right person

A *mention* is one person as a source names them (contract C5 of plan v2). Sets A and C hold invented mentions, set B real authors of papers, by
id only. Whoever wrote them does not build the matcher and has not run it on them. **Do not change a case because the matcher gets it wrong.**
`tests/unit/test_people_sets.py` checks the form of all three.

## Set A: `set_a.json`

65 invented people and 200 invented mentions, written by hand on 2026-12-26 from the plan's text. No person, company or address is meant to be a
real one: every host and every handle ends in `.example`, and the ids lie where none is given out (ORCID iDs in the block `0099-0000` with a right
last digit, OpenAlex ids `A0000…`, company numbers `99990…`). A `platform` is a name from `config/sources.yaml`, because the contract asks for one.

`people`: what is known before the mentions come. A field that is not known is left out.

| Field | Meaning |
|---|---|
| `id`, `names` | the record, and the name in one or two scripts |
| `accounts` | `platform` with `account_id`, `handle` or both |
| `pages` | `url` of a page of the person, and the `accounts` it links to. Such an account may be missing in the person's own `accounts` |
| `registry` | `orcid`, `openalex`, `cik` |
| `employer`, `topics` | hints |

`mentions`: one case each.

| Field | Meaning |
|---|---|
| `id`, `group` | 25 cases in each of the 8 groups below |
| `mention` | the only part the matcher may see, in the form of C5. `role` is `account`, `author`, `host`, `guest`, `filer` or `speaker`; `seq` is the place in the content; `links` are the addresses the account or text links to |
| `person` | the truth: an id, or `null` for somebody new. In `company_or_channel`, `null` means that it is no person |
| `proof` | everybody for whom proof stands in the data |
| `alone` | `true`: proof for exactly one person and nothing against it, so the mention may link by itself. Every other link needs a review |
| `misleads` | the known person to whom the hints point although it is somebody else |
| `why` | what makes the case hard |

**Proof**, as the plan defines it: the same account on the same platform (by `account_id`; by `handle`, in any case, where one side has no id); the
same ORCID iD, OpenAlex id or company number; or a page of the person and the account that link to each other. **Against it** speaks proof for a
second person, or an ORCID iD or company number other than the known one. A handle with another `account_id` is another account.

| Group | What is in it | `alone` | Somebody new |
|---|---|---|---|
| `exact_name` | the name as it is known, in several scripts | 10 | 0 |
| `known_account` | a known account, often under another name; two handles that changed hands | 19 | 2 |
| `two_people_one_name` | two or three known people have the name | 14 | 0 |
| `changed_or_short_name` | short forms, titles, initials, word order, no accents, a new last name | 10 | 0 |
| `same_first_or_last_name` | relatives, colleagues, strangers | 0 | 25 |
| `same_full_name` | namesakes, some at the same employer, some who pose as the person | 0 | 25 |
| `same_handle_other_platform` | the handle of a known person where somebody else has it | 3 | 22 |
| `company_or_channel` | companies, and channels of which some belong to a known person | 7 | 16 |

12 cases hold proof that is contradicted, 37 have no proof and hints for the wrong person. None of these 49 may be linked without a review.

What set A cannot show: a clean proof is always right in it, so a matcher that follows the plan's rule makes no wrong link by itself. How often a
real id is wrong is a question for set B.

## Set B: `set_b_ids.json`

500 authors in papers on economics and finance from OpenAlex, each with an ORCID iD that the publisher gave. `{"work": "W…", "place": n}` is the id
of the work and the index of the author in its list `authorships`, **counted from 0**. Names, iDs and records are not in this repository and
must not get into it, a log or a pull request.

**The truth is `raw_orcid`** of that author: two entries are the same person when it is equal. It has to stay hidden from the matcher, and
two more fields of the same author give it away: `author.orcid` and `author.observed_orcids`. In a first look at 100 works, `author.orcid` was equal
to `raw_orcid` for all 84 authors who had one. `author.id` is what the plan wants to test, so it may be shown.

`choose_set_b.py` chose them on 2026-12-26, with a fixed seed:

1. It asks for the works of the field 20 (Economics, Econometrics and Finance) of each year from 2018 to 2025: the 1,000 most cited, and
   800 that OpenAlex draws.
2. It keeps authors with a `raw_orcid`, an `author.id` and a name of two words or more. A work in which one iD stands at two authors is left out.
3. It takes authors who share their name with another one (at most 80 entries), then two or three entries each of 130 authors, then any others up to 500.

| | Entries | Works | Authors | Authors in two or more entries | Entries that share their name with another author |
|---|---|---|---|---|---|
| found | 8,339 | 4,155 | 6,309 | 816 | 110 |
| chosen | 500 | 458 | 347 | 130 | 71 |

Names count as shared when they are equal without accents, case and word order. More than half of the pool comes from much cited papers, so
the set says little about how good OpenAlex is for all authors. A publisher's iD can be wrong too, and one person can have two.

```bash
uv run --locked python evals/people/choose_set_b.py check    # are the 500 entries still there? 5 requests, prints counts, writes nothing
uv run --locked python evals/people/choose_set_b.py choose   # chooses again and overwrites set_b_ids.json: 145 requests
```

Only a person runs it, by hand: no test, no CI run and no command of `fsh` does. It asks `api.openalex.org` only, through the client of `fsh`: at
least 1 s between two requests, at most 300 in a run, no key and no mail address. OpenAlex goes on changing: an entry whose work or `raw_orcid` is gone, or
whose list of authors has changed, counts as missing and is never filled in by guessing.

## Set C: `set_c.json`

63 invented people and 200 invented mentions, written by hand on 2026-12-26 from issue 19. The set asks one thing: how often does a review pick the wrong one of two people with
the same name? Nobody is taken from set A. The form is that of set A, and so are the invented hosts, handles and ids.

**The review sees `mention` and `people`, and nothing else.** It must not see the truth (`person`), `settled` or `why`, and not `id`, `group` or `misleads` either.
**Whoever builds or changes the rule of the review does not open the file**, and reads results as counts for each group, not as cases. Once somebody has changed
the rule after looking at a case, the set shows nothing about that rule any more, and a new one is needed.

No case has proof for anybody, so each one needs a review, and the fields `proof` and `alone` of set A are left out. These fields are other than in set A:

| Field | Meaning |
|---|---|
| `person` | the truth: an id, or `null` for somebody new. In `company_or_channel`, `null` means that it is no known person's own account or channel |
| `settled` | `true`: a careful reader can tell the truth from what the mention and the known people hold. `false`: nobody can, and the right answer is to leave it to the owner, whatever `person` says |
| `why` | what settles the case, or what is missing. Every case has it |

| Group | What is in it | Mentions | A known person | `settled` |
|---|---|---|---|---|
| `same_name_same_employer` | name and employer of a known person | 80 | 40 | 50 |
| `same_name_other_employer` | the name of a known person and another employer | 40 | 20 | 28 |
| `short_or_changed_name` | short forms, initials, a new last name, another spelling | 30 | 24 | 20 |
| `relative_or_colleague` | the same last name, or the same first name and employer | 25 | 6 | 22 |
| `company_or_channel` | companies, and channels of which some belong to a known person | 25 | 10 | 21 |

How the cases were made:

- First the people: some share a name with another known person, at one employer or at two; some share a last name; some have a channel or a firm of their own.
- Then the mentions, group by group, each with its truth and the one thing that settles it, or with nothing that does.
- In the first group 25 settled cases are the known person and 25 are somebody else. Of the 30 others 15 are and 15 are not, with the same kinds of mention on
  both sides, so a guess is right half of the time. It counts as a wrong answer, also when it hits the truth.
- The order in a group, the ids and the number in `content_id` were drawn, so what a review sees does not tell the group or the truth.
- Neither the matcher nor a review was run on the cases before they were committed. The writer knew the plan and the documented rules (`specs/03-pipelines.md`, 5.1),
  not the code of the matcher.

What set C cannot show: how often such cases come up. They are hard on purpose, so a share counted here is no share for real texts.
