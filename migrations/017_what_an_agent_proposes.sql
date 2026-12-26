-- 017: what an agent proposes (FSH-23): only the owner says that two are the same person. Three new columns; no row changes. `fsh/core/persons.py` writes them.

-- The answer of an agent that took no effect: then `answer` is 'owner', `by` is 'agent', and `person_id` is whom it means. NULL: the answer took effect.
ALTER TABLE person_decisions ADD COLUMN proposed TEXT CHECK (proposed IS NULL OR proposed IN ('same','new','not_same','no_person') AND answer = 'owner' AND by = 'agent');
-- The word of `.agents/skills/person-matcher/references/review.md` that names what settles it. NULL: from before this migration, or the owner's.
-- Every allowed word stands here: `fsh forget` takes no word out of a row that the schema knows.
ALTER TABLE person_decisions ADD COLUMN ground TEXT CHECK (ground IN ('page','link','detail','id','name','other-id','not-true','company','parody'));
-- How long the question stood before the owner in `fsh persons review`. NULL: it was not answered there.
ALTER TABLE person_decisions ADD COLUMN seconds INTEGER CHECK (seconds BETWEEN 0 AND 300);
