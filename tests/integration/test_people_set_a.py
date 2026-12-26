"""Set A of `evals/people/` without a review: what the matcher does by itself. No request and no database; set B stays on the computer of the user."""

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
    numbers = eval_cli.measure(cases, verdicts, None)
    assert numbers["links_by_itself"] == {"right": 60, "of": 60, "share": 1.0} and numbers["questions"] == 119


def test_the_recorded_review_of_set_a_gives_the_numbers_of_the_readme():
    """A regression check. Two of these numbers miss their target; that is recorded in `evals/README.md`, not hidden here."""
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    answers, why = eval_cli.read_review(eval_cli.evals_dir() / "baseline" / "2026-12-26" / "people_a.json", eval_cli.questions(cases, verdicts))
    assert why is None
    got = eval_cli.measure(cases, verdicts, answers)
    assert {k: (got[k]["right"], got[k]["of"]) for k in eval_cli.PEOPLE_TARGETS} == {
        "links_by_itself": (60, 60), "after_review": (157, 166), "links_after_review": (94, 99), "found": (94, 110)}
    assert got["left_to_the_owner"] == 34 and len(got["wrong"]) == 9 and sum(w["by_itself"] for w in got["wrong"]) == 1
