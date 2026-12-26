"""Set A of `evals/people/`: what the matcher does by itself, and what the recorded review of 2026-12-27 comes to. No request and no database; set B stays on the
computer of the user."""

from __future__ import annotations

from fsh.core import eval_cli, evidence


def test_ppl_r1_set_a_without_a_review():
    """It links only mentions that the set marks as `alone`, each to the true person, and asks about all others for which there is a hint. The set was written when the
    OpenAlex id was a proof: a mention that it marks because of that id alone is a question now."""
    marks = {m["id"]: m for m in eval_cli.read(eval_cli.evals_dir() / "people" / "set_a.json")["mentions"]}
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    assert len(cases) == 200
    for case, v in zip(cases, verdicts):
        if v.status == "linked":
            assert marks[case.id]["alone"] and v.person == case.truth, f"PPL-R1: {case.id} is linked to {v.person}"
        elif marks[case.id]["alone"]:
            who = next(c for c in v.candidates if c.id == case.truth)
            assert evidence.SAME_OPENALEX in dict(who.hints) and not who.proof, f"PPL-R1: {case.id} is {v.status}"
        if case.truth not in (eval_cli.NOBODY, eval_cli.SOMEBODY_NEW):
            assert case.truth in {c.id for c in v.candidates}, f"{case.id}: the one who is meant is not among the candidates"
    numbers = eval_cli.measure("a", cases, verdicts, None)
    assert numbers["links_by_itself"] == {"right": 60, "of": 60, "share": 1.0} and numbers["questions"] == 119


def test_the_review_from_before_the_grounds_no_longer_counts():
    """It answered other questions (`evals/README.md`). The newest review is the one that the score reads."""
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    _, why = eval_cli.read_review(eval_cli.evals_dir() / "baseline" / "2026-12-26" / "people_a.json", eval_cli.questions("a", cases, verdicts), eval_cli.people_behind("a", cases, verdicts))
    assert why == "the review belongs to other questions than the matcher asks now"


def test_the_recorded_review_of_set_a_links_nobody():
    """The numbers of `evals/README.md`. A change of the rule or of the questions makes the review void, and a change of what takes effect shows here."""
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    behind = eval_cli.people_behind("a", cases, verdicts)
    answers, why = eval_cli.read_review(eval_cli.evals_dir() / "baseline" / "2026-12-27" / "people_a.json", eval_cli.questions("a", cases, verdicts), behind)
    assert why is None
    got = eval_cli.measure("a", cases, verdicts, answers)
    assert got["links_by_agents"] == 0 and got["settled_by_agents"] == {"right": 20, "of": 20, "share": 1.0} and got["left_to_the_owner"] == 99
    assert [(got[n]["right"], got[n]["of"]) for n in ("after_review", "links_after_review", "found")] == [(124, 126), (67, 67), (67, 110)]
