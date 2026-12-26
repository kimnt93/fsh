"""Set A of `evals/people/` without a review: what the matcher does by itself. No request and no database; set B stays on the computer of the user."""

from __future__ import annotations

from fsh.core import eval_cli


def test_ppl_r1_set_a_without_a_review():
    """It links exactly the mentions that the set marks as `alone`, each to the true person, and asks about all others for which there is a hint."""
    marks = {m["id"]: m for m in eval_cli.read(eval_cli.evals_dir() / "people" / "set_a.json")["mentions"]}
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    assert len(cases) == 200
    for case, v in zip(cases, verdicts):
        linked = v.status == "linked"
        assert linked is marks[case.id]["alone"], f"PPL-R1: {case.id} is {v.status}"
        assert not linked or v.person == case.truth, f"PPL-R1: {case.id} is linked to {v.person}"
        if v.status == "review" and case.truth not in (eval_cli.NOBODY, eval_cli.SOMEBODY_NEW):
            assert case.truth in {c.id for c in v.candidates}, f"{case.id}: the one who is meant is not among the candidates"
    numbers = eval_cli.measure(cases, verdicts, None)
    assert numbers["links_by_itself"] == {"right": 63, "of": 63, "share": 1.0}
    lost = [c.id for c, v in zip(cases, verdicts) if v.status == "new" and c.truth not in (eval_cli.NOBODY, eval_cli.SOMEBODY_NEW)]
    assert not lost, f"nobody is asked about {lost}"
