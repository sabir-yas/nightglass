"""The cases from docs/EVALS.md."""

import pytest

from evals.harness import assess_case, case_result, load_cases

# Expectations that need the routing and handoff code (M4, M5). Shrinks to nothing.
NOT_YET = {"task", "llm_call"}

CASES = load_cases("quality") + load_cases("scoring")
RUNS = [
    (case, site, expected)
    for case in CASES
    for site, expected in case.get("expect_by_site", {"site_a": case.get("expect")}).items()
]


@pytest.mark.parametrize(
    "case,site,expected", RUNS, ids=[f"{case['id']}-{site}" for case, site, _ in RUNS]
)
def test_case(case, site, expected):
    gate = assess_case(case, site)
    assert len(gate.assessments) == len(case.get("residents", [{}]))
    expected = {k: v for k, v in expected.items() if k not in NOT_YET}
    for assessment in gate.assessments:
        actual = case_result(assessment, site) | {"unmatched": len(gate.unmatched)}
        assert {k: actual[k] for k in expected} == expected


def test_every_case_is_present():
    assert [case["id"] for case in CASES] == [f"Q{n:02}" for n in range(1, 20)] + [
        f"S{n:02}" for n in range(1, 9)
    ]
