"""The cases from docs/EVALS.md."""

import pytest

from evals.harness import assess_case, gate_result, load_cases

# Expectations that need code from a later milestone. Shrinks to nothing by M4.
NOT_YET = {"rules", "score", "band", "task", "llm_call"}


@pytest.mark.parametrize("case", load_cases("quality"), ids=lambda c: c["id"])
def test_quality_case(case):
    assessments = assess_case(case)
    assert len(assessments) == len(case.get("residents", [{}]))
    expected = {k: v for k, v in case["expect"].items() if k not in NOT_YET}
    for assessment in assessments:
        actual = gate_result(assessment)
        assert {k: actual[k] for k in expected} == expected
