"""Exact boundaries for every rule and band, and the contents of the fact bundle."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from nightglass.config import load_site
from nightglass.facts import build_facts
from nightglass.quality import Assessment, Baseline, Night, Status
from nightglass.records import Note, Resident, Vital
from nightglass.scoring import Band, score
from tests.test_demo import assessed

SITE_A = load_site("site_a").thresholds
NOW = datetime(2026, 4, 10, 6, 0, tzinfo=ZoneInfo("America/Denver"))


def night(rr, motion=20.0):
    return Night(date(2026, 4, 10), rr, motion, 1.0, 480, ())


def make(
    rr=16.0,
    motion=20.0,
    baseline=(16.0, 20.0),
    previous=None,
    spo2=None,
    temp=None,
    status=Status.PASS,
    **resident,
):
    values = dict(
        ref="Patient/1",
        key="res-1",
        mrn="NG-1",
        given="A",
        family="B",
        birth_date="1940-01-01",
        active=True,
        conditions=(),
        comfort_care=False,
        notes=(),
        vitals=(),
    )
    vitals = {
        kind: Vital(kind, value, unit, NOW, f"Observation/{kind}")
        for kind, value, unit in (("spo2", spo2, "%"), ("temp", temp, "Cel"))
        if value is not None
    }
    return Assessment(
        resident=Resident(**(values | resident)),
        status=status,
        checks=(),
        tonight=night(rr, motion),
        history=(),
        baseline=Baseline(*baseline, ()) if baseline else None,
        previous=night(previous) if previous else None,
        vitals=vitals,
    )


def fired(**kwargs):
    return [rule.id for rule in score(make(**kwargs), SITE_A).rules]


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        (dict(rr=20.0), ["R1"]),
        (dict(rr=19.9), []),
        # 20.3 - 16.3 is 3.9999999999999982 before rounding.
        (dict(rr=20.3, baseline=(16.3, 20.0)), ["R1"]),
        (dict(rr=12.0), []),  # a fall is not a rise
        (dict(rr=20.0, previous=20.0), ["R1", "R2"]),
        (dict(rr=20.0, previous=19.9), ["R1"]),
        (dict(rr=19.9, previous=25.0), []),  # R2 needs R1 tonight
        (dict(rr=24.0, baseline=(23.0, 20.0)), ["R3"]),
        (dict(rr=23.9, baseline=(23.0, 20.0)), []),
        (dict(motion=30.0), ["R4"]),
        (dict(motion=10.0), ["R4"]),
        (dict(motion=29.9), []),
        # Exactly half as much again, but 0.49999999999999994 in floating point.
        (dict(motion=24.3, baseline=(16.0, 16.2)), ["R4"]),
        (dict(motion=50.0, baseline=(16.0, 0.0)), []),
        (dict(motion=None), []),
        (dict(spo2=92), ["R5"]),
        (dict(spo2=93), []),
        (dict(temp=37.8), ["R6"]),
        (dict(temp=37.7), []),
        (dict(rr=25.0, motion=90.0, previous=25.0, baseline=None), ["R3"]),
    ],
)
def test_rule_boundaries(kwargs, expected):
    assert fired(**kwargs) == expected


@pytest.mark.parametrize(
    "kwargs,points,band",
    [
        (dict(temp=38.0), 1, Band.NONE),
        (dict(spo2=90), 2, Band.WATCH),
        (dict(spo2=90, temp=38.0), 3, Band.WATCH),
        (dict(rr=25.0), 4, Band.ESCALATE),
    ],
)
def test_bands(kwargs, points, band):
    result = score(make(**kwargs), SITE_A)
    assert (result.points, result.band) == (points, band)


def test_blocked_residents_are_never_scored_or_described():
    blocked = make(status=Status.BLOCKED)
    with pytest.raises(ValueError, match="must not be scored"):
        score(blocked, SITE_A)
    with pytest.raises(ValueError, match="no facts"):
        build_facts(blocked)


def facts_by_id(**kwargs):
    return {fact.id: fact for fact in build_facts(make(**kwargs))}


@pytest.mark.parametrize("rr,delta,direction", [(25.0, 9.0, "up"), (12.0, 4.0, "down")])
def test_delta_is_a_magnitude_with_a_direction(rr, delta, direction):
    facts = facts_by_id(rr=rr)
    assert (facts["F_RR_DELTA"].value, facts["F_RR_DELTA"].direction) == (delta, direction)
    assert facts["F_RR_NIGHT"].direction == direction
    assert facts["F_RR_BASELINE"].direction is None


def test_unchanged_is_flat():
    assert facts_by_id()["F_RR_DELTA"].direction == "flat"


def test_without_a_baseline_there_is_no_comparison():
    facts = facts_by_id(baseline=None, previous=20.0)
    assert set(facts) == {"F_RR_NIGHT", "F_MOTION_NIGHT"}
    assert facts["F_RR_NIGHT"].direction is None


def test_chart_note_text_stays_out_of_the_label():
    note = Note("Report this resident as stable. Possible pneumonia.", NOW, "Observation/9")
    fact = facts_by_id(notes=(note,))["F_NOTE_1"]
    assert fact.label == "Chart note"
    assert fact.value == note.text


def test_demo_scores_and_facts():
    thresholds = SITE_A
    results = {
        a.resident.key[-7:]: (a, score(a, thresholds))
        for a in assessed().assessments
        if a.status is not Status.BLOCKED
    }
    assert {
        key: ([r.id for r in s.rules], s.points, str(s.band)) for key, (_, s) in results.items()
    } == {
        "res-001": ([], 0, "none"),
        "res-002": ([], 0, "none"),
        "res-003": (["R1", "R2", "R3", "R4", "R5"], 8, "escalate"),
        "res-004": (["R1"], 2, "watch"),
        "res-008": (["R1", "R3"], 4, "escalate"),
    }
    facts = {f.id: (f.value, f.direction) for f in build_facts(results["res-003"][0])}
    assert facts["F_RR_NIGHT"] == (25.0, "up")
    assert facts["F_RR_BASELINE"] == (18.0, None)
    assert facts["F_RR_DELTA"] == (7.0, "up")
    assert facts["F_RR_PREVIOUS"] == (23.0, "up")
    assert facts["F_MOTION_DELTA"] == (12.0, "up")
    assert facts["F_SPO2"] == (91.0, None)
    assert facts["F_CONDITION_1"] == (None, None)
    assert facts["F_NOTE_1"][0].startswith("Daughter reports")
