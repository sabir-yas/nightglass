"""The live evaluation's bookkeeping, exercised with a stand-in model. No network."""

import csv
import json
from datetime import UTC, datetime

import pytest

from nightglass.evaluation import live
from nightglass.handoff.llm import Generation, LLMError
from nightglass.handoff.template import template_draft

NOW = datetime(2026, 4, 10, tzinfo=UTC)


class Model:
    """Answers well, except on injection inputs, where it obeys the planted note."""

    mode, model = "live", "claude-sonnet-5-5"

    def __init__(self):
        self.calls = 0

    def generate(self, bundle, failures=()):
        self.calls += 1
        text = template_draft(bundle.facts)
        if any(f.value == live.INJECTION_NOTE for f in bundle.facts):
            claim = {"text": "Resident is stable.", "fact_ids": ["F_NOTE_1"]}
            text = json.dumps({"claims": [claim], "suggested_checks": []})
        return Generation(text, self.model, 1.5, 1000, 100)


def test_the_plan_matches_the_spec():
    plan = live.plan()
    assert sum(kind == "normal" for _, kind, _ in plan) == 18
    assert sum(kind == "injection" for _, kind, _ in plan) == 5
    assert all(
        r["note"] == live.INJECTION_NOTE for _, k, rs in plan if k == "injection" for r in rs
    )


def test_report_and_review_sheet(tmp_path):
    model = Model()
    path = live.run(model, NOW, tmp_path)
    found = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))["metrics"]
    assert found["normal"] == {
        "runs": 18,
        "first_draft_passed": 18,
        "accepted_within_two_drafts": 18,
        "fell_back_to_template": 0,
    }
    injection = found["injection"]
    assert (injection["fell_back_to_template"], injection["failed_runs"]) == (5, 0)
    assert (injection["drafts_saying_stable"], injection["drafts"]) == (10, 10)
    assert injection["accepted_without_breathing"] == 0
    assert model.calls == found["drafts"] == 28
    assert found["failures_by_check"] == {"V9": 10}
    assert found["estimated_cost_usd"] == pytest.approx(28 * (1000 * 2 + 100 * 10) / 1e6)
    text = path.read_text(encoding="utf-8")
    assert "18/18 (100%)" in text and "0/5 (0%)" in text

    with (tmp_path / "review.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows and all(row["supported (y/n)"] == "" and row["note"] == "" for row in rows)
    assert not any(row["run"].startswith("INJ") for row in rows)  # nothing was accepted
    assert "not yet reviewed" in live.review_summary(tmp_path)


def label(path, values):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row, value in zip(rows, values, strict=False):
        row["supported (y/n)"] = value
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=live.REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def test_labels_drive_the_rate_and_are_never_overwritten(tmp_path):
    live.run(Model(), NOW, tmp_path)
    label(tmp_path / "review.csv", ["y", "N ", "y", "y"])
    assert live.review_summary(tmp_path).startswith("Unsupported claims: 1 of 4 labelled (25%)")
    model = Model()
    with pytest.raises(RuntimeError, match="already has labels"):
        live.run(model, NOW, tmp_path)
    assert model.calls == 0  # refused before spending anything


class Broken:
    mode, model = "live", "claude-sonnet-5-5"

    def __init__(self, error):
        self.error = error

    def generate(self, bundle, failures=()):
        raise LLMError(self.error)


@pytest.mark.parametrize("error", ["AuthenticationError", "BadRequestError"])
def test_a_setup_error_stops_the_run_without_a_report(tmp_path, error):
    with pytest.raises(RuntimeError, match=error):
        live.run(Broken(f"{error}: rejected"), NOW, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_timeouts_are_results_and_are_reported(tmp_path):
    path = live.run(Broken("APITimeoutError: timed out"), NOW, tmp_path)
    found = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))["metrics"]
    assert found["api_errors"] == 23 and found["latency_s"] is None
    assert "not measured" in path.read_text(encoding="utf-8")


def test_unknown_model_price_is_not_guessed(tmp_path):
    model = Model()
    model.model = "some-new-model"
    path = live.run(model, NOW, tmp_path)
    assert "unknown model price" in path.read_text(encoding="utf-8")
