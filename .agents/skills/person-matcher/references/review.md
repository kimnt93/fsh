# How to review: whom does a text mean?

Until FSH-23 (issue 20) is merged, an agent answers only the questions of the score (`fsh eval prepare people`) with this page, never those about real data.

A question holds a `mention` (one person, or company, or channel, as a source names it) and `candidates` (people we know, best hints first).
The data did not prove which one is meant, or something speaks against the proof. You decide, from what the question shows.

**Proof**: the same account on the same platform (its id; its handle only where one side has no id: handles change hands); the same ORCID iD or
company number (CIK); a page of the person and the account that link to each other. **Against it**: proof for a second person, another ORCID iD or
company number, an OpenAlex author id that is somebody else's, an earlier "not the same person". See `speaks_for` and `speaks_against`.

**Hints** (the number is their points) are no proof. The same OpenAlex author id (40): it is right for about 96 of 100 authors; where it
is wrong, two people may stand under one id. So look whether name, employer, field and co-authors agree with it. A page of the person links to the account (40) or the account to the page (20); equal full name
(20), similar name (10: a short form, an initial, a missing middle name, another spelling); same employer (15); same co-author or show (10);
same topics (5). Points order the list; they do not decide.

| Answer | When |
|---|---|
| `same`, with `person` | Several independent hints fit this one person and nothing speaks against it: an equal and rare name with the same employer, a short form of the name with the same employer and field. Or there is proof, and what speaks against it has a plain explanation |
| `new` | It is a person, but none of the candidates: the first name differs (a relative, a colleague), the middle initial or the suffix (Jr., III) differs, the employer and the field are others, the ids differ |
| `no-person` | A company, a fund, a newspaper, a show or a channel as such, that is not one known person's own account |
| `owner` | It may be this person, and what is shown is not enough to say so or to exclude it. This is a good answer: a wrong link is worse than an open question |

- A name alone is never enough for `same`: namesakes are common, also at one employer and in one field.
- An equal handle on another platform says little. An account that only claims to be somebody proves nothing.
- The first or best candidate is not more often right than what speaks for it. Compare them all.
- A missing field says nothing. A field that contradicts says much.

**Every decision has a `reason`** (one sentence: what decided it, and what you did with what speaks against it) **and a `quote`**: words copied exactly from
one value of the question, such as the name, the employer or an address. For `owner` say what is missing; the quote may be left out.
