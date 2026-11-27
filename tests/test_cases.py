"""The cases from docs/EVALS.md, run through the full pipeline."""

from datetime import UTC, datetime

import pytest

from nightglass.evaluation import report
from nightglass.evaluation.harness import Result, run_all, run_case


@pytest.fixture(scope="module")
def results():
    return {r.id: r for r in run_all()}


def ids(prefix, count):
    return [f"{prefix}{n:02}" for n in range(1, count + 1)]


ALL = ids("Q", 19) + ids("S", 8) + ids("W", 11) + ids("H", 16)


def test_every_case_is_present(results):
    assert list(results) == ALL


@pytest.mark.parametrize("case_id", [i for i in ALL if i != "H10"])
def test_case(results, case_id):
    assert results[case_id].passed, results[case_id].details


def test_the_known_gap_is_recorded_and_not_counted(results):
    assert results["H10"].passed is None and results["H10"].details


def test_the_first_spec_has_39_counted_cases(results):
    original = [r for r in results.values() if not r.added and r.passed is not None]
    assert len(original) == 39


def test_failures_stay_in_the_report(tmp_path):
    failing = Result("quality", "Q99", "broken", False, False, ("expected 1, got 2",))
    recorded = Result("verifier", "H10", "gap", False, None, ("passed every check",))
    path = report.write([failing, recorded], datetime(2026, 1, 1, tzinfo=UTC), tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Cases from the first spec: 0/1 passed" in text
    assert "**Q99** broken: expected 1, got 2" in text
    assert path.with_suffix(".json").exists()


def test_a_wrong_expectation_is_reported():
    case = {"id": "Q97", "title": "wrong", "expect": {"score": 9}}
    (result,) = run_case("scoring", case)
    assert result.passed is False and "expected 9, got 0" in result.details[0]


def test_a_crashing_case_is_reported_as_failed():
    case = {"id": "Q98", "title": "bad", "residents": [{"nope": 1}], "expect": {}}
    (result,) = run_case("quality", case)
    assert result.passed is False and "crashed: ValidationError" in result.details[0]
