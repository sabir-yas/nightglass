"""Boundaries and awkward inputs for the quality gate."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from nightglass import nights
from nightglass.quality import Status, assess
from nightglass.records import Assignment, Reading, Resident, Roster, Vital

TZ = ZoneInfo("America/Denver")
TONIGHT = date(2026, 4, 10)
AS_OF = datetime(2026, 4, 10, 6, 30, tzinfo=TZ)


def resident(ref="Patient/1", mrn="NG-1", **changes):
    values = dict(
        ref=ref,
        key=ref,
        mrn=mrn,
        given=f"Given {ref}",
        family="Family",
        birth_date="1940-01-01",
        active=True,
        conditions=(),
        comfort_care=False,
        notes=(),
        vitals=(),
    )
    return Resident(**(values | changes))


def night(morning=TONIGHT, count=480, rr=None, mrn="NG-1", motion=20.0, device="dev-1"):
    """`count` consecutive minutes from 22:00, alternating rr so nothing looks flat."""
    start, _ = nights.window(morning, TZ)
    return [
        Reading(
            device,
            mrn,
            (start + timedelta(minutes=i)).astimezone(TZ).isoformat(),
            rr(i) if rr else 16.0 + (i % 2) / 10,
            motion,
        )
        for i in range(count)
    ]


def history(count=7, **kwargs):
    return [r for n in range(1, count + 1) for r in night(TONIGHT - timedelta(days=n), **kwargs)]


def gate(readings, *residents, assignments=None):
    residents = residents or (resident(),)
    if assignments is None:  # each resident holds their own copy of the device
        assignments = tuple(Assignment("dev-1", r.ref, None, None) for r in residents)
    return assess(Roster(residents, assignments), readings, AS_OF, TZ)


def only(result):
    (assessment,) = result.assessments
    return assessment, [c.id for c in assessment.checks]


@pytest.mark.parametrize(
    "count,expected",
    [(287, ["DQ01"]), (288, ["DQ02"]), (383, ["DQ02"]), (384, []), (480, [])],
)
def test_coverage_boundaries(count, expected):
    assert only(gate(night(count=count) + history()))[1] == expected


def test_no_readings_tonight_blocks():
    assessment, ids = only(gate(history()))
    assert ids == ["DQ01"] and assessment.tonight.rr is None


@pytest.mark.parametrize("flat,expected", [(29, []), (30, ["DQ03"])])
def test_flatline_boundary(flat, expected):
    def rr(i):
        return 18.0 if i < flat else 16.0 + (i % 2) / 10

    assert only(gate(night(rr=rr) + history()))[1] == expected


def test_a_missing_minute_breaks_a_flat_run():
    rows = night(rr=lambda i: 18.0 if i < 41 else 16.0 + (i % 2) / 10)
    del rows[20]  # 20 flat, a gap, 20 flat
    assert only(gate(rows + history()))[1] == []


@pytest.mark.parametrize("bad,expected", [(24, []), (25, ["DQ04"])])
def test_implausible_limit_is_strictly_over_five_percent(bad, expected):
    def rr(i):
        return 90.0 if i % 10 == 0 and i < bad * 10 else 16.0 + (i % 2) / 10

    assert only(gate(night(rr=rr) + history()))[1] == expected


@pytest.mark.parametrize(
    "value,plausible", [(3.9, False), (4.0, True), (60.0, True), (60.1, False)]
)
def test_rr_range_is_inclusive(value, plausible):
    rows = night()
    rows[-1] = Reading("dev-1", "NG-1", rows[-1].ts, value, 20.0)
    assert only(gate(rows + history()))[0].tonight.rows_used == (480 if plausible else 479)


def test_repeated_minutes_do_not_inflate_coverage():
    rows = night(count=240)
    assert only(gate(rows + rows + history()))[0].tonight.coverage == 0.5


@pytest.mark.parametrize(
    "stamp",
    [
        "2026-04-10T01:00:00",
        "not a time",
        "0001-01-01T00:00:00+00:00",
        "9999-12-31T23:00:00",
        "",
        "2026-04-10T06:31:00-06:00",
    ],
)
def test_bad_timestamps_degrade_tonight(stamp):
    rows = night() + history() + [Reading("dev-1", "NG-1", stamp, 16.0, 20.0)]
    assert only(gate(rows))[1] == ["DQ10"]


def test_daytime_rows_are_ignored():
    rows = night() + history() + [Reading("dev-1", "NG-1", "2026-04-09T14:00:00-06:00", 99.0, 20.0)]
    assert only(gate(rows))[1] == []


def test_offsetless_row_on_an_earlier_night_only_spoils_that_night():
    stray = Reading("dev-1", "NG-1", "2026-04-09T01:00:00", 16.0, 20.0)
    assessment, ids = only(gate(night() + history() + [stray]))
    assert ids == [] and assessment.previous is None
    assert date(2026, 4, 9) not in assessment.baseline.mornings


def test_offsets_other_than_local_are_understood():
    rows = [
        Reading(
            r.device_id,
            r.mrn,
            datetime.fromisoformat(r.ts).astimezone(ZoneInfo("UTC")).isoformat(),
            r.rr,
            r.motion_index,
        )
        for r in night()
    ]
    assessment, ids = only(gate(rows + history()))
    assert ids == [] and assessment.tonight.coverage == 1.0


@pytest.mark.parametrize("count,expected", [(2, ["DQ08"]), (3, [])])
def test_baseline_needs_three_nights(count, expected):
    assert only(gate(night() + history(count)))[1] == expected


def test_baseline_takes_seven_most_recent_usable_nights():
    rows = night() + history(10)
    spoiled = TONIGHT - timedelta(days=2)
    rows = [r for r in rows if r not in night(spoiled)] + night(spoiled, count=300)
    baseline = only(gate(rows))[0].baseline
    assert [(TONIGHT - m).days for m in baseline.mornings] == [1, 3, 4, 5, 6, 7, 8]


def test_previous_night_must_be_adjacent_and_usable():
    skip = [r for r in history() if r not in night(TONIGHT - timedelta(days=1))]
    assert only(gate(night() + skip))[0].previous is None
    assert only(gate(night() + history()))[0].previous.morning == date(2026, 4, 9)


def vital(kind, value, unit, hours):
    return Vital(kind, value, unit, AS_OF - timedelta(hours=hours), f"Observation/{hours}")


def assess_vitals(*vitals):
    return only(gate(night() + history(), resident(vitals=vitals)))


@pytest.mark.parametrize("hours,used", [(24, True), (24.01, False)])
def test_vital_age_limit(hours, used):
    assessment, ids = assess_vitals(vital("spo2", 95, "%", hours))
    assert ("spo2" in assessment.vitals) is used
    assert ids == ([] if used else ["DQ09"])


def test_future_vitals_are_never_used():
    assessment, ids = assess_vitals(vital("spo2", 80, "%", -1), vital("spo2", 95, "%", 2))
    assert assessment.vitals["spo2"].value == 95 and ids == []


@pytest.mark.parametrize(
    "value,unit,expected",
    [
        (30.0, "Cel", 30.0),
        (45.0, "Cel", 45.0),
        (29.9, "Cel", None),
        (45.1, "Cel", None),
        (86.0, "[degF]", 30.0),
        (310.0, "K", None),
        (float("nan"), "Cel", None),
        (float("inf"), "Cel", None),
    ],
)
def test_temperature_limits(value, unit, expected):
    assessment, ids = assess_vitals(vital("temp", value, unit, 1))
    temp = assessment.vitals.get("temp")
    assert (temp.value if temp else None) == expected
    assert ids == ([] if expected else ["DQ05"])


def test_excluded_temperature_falls_back_to_an_older_one():
    assessment, ids = assess_vitals(vital("temp", 99, "Cel", 1), vital("temp", 37.0, "Cel", 5))
    assert assessment.vitals["temp"].value == 37.0 and ids == ["DQ05"]
    assert assessment.status == Status.DEGRADED


def test_identity_match_ignores_case_and_spaces():
    one = resident("Patient/1", "NG-1", given="Ann", family="Ash")
    two = resident("Patient/2", "NG-2", given=" ann ", family="ASH")
    result = gate([], one, two)
    assert all("DQ06" in [c.id for c in a.checks] for a in result.assessments)


def shared(end):
    start = AS_OF - timedelta(days=60)
    return (
        Assignment("dev-1", "Patient/1", start, end),
        Assignment("dev-1", "Patient/2", start, None),
    )


@pytest.mark.parametrize(
    "days_ago,blocked", [(30, False), (7, True), (0, True)], ids=["old", "baseline", "tonight"]
)
def test_only_relevant_device_overlaps_block(days_ago, blocked):
    rows = night() + history() + night(mrn="NG-2") + history(mrn="NG-2")
    end = AS_OF - timedelta(days=days_ago)
    result = gate(rows, resident(), resident("Patient/2", "NG-2"), assignments=shared(end))
    for assessment in result.assessments:
        assert ("DQ07" in [c.id for c in assessment.checks]) is blocked


def swapped_rooms(mrn, before, after):
    """Eight nights of readings: device `before` until two days ago, then `after`."""
    return [
        r
        for ago in range(8)
        for r in night(TONIGHT - timedelta(days=ago), mrn=mrn, device=before if ago >= 2 else after)
    ]


def test_handover_without_overlap_is_fine():
    swap = datetime(2026, 4, 8, 12, 0, tzinfo=TZ)
    assignments = (
        Assignment("dev-1", "Patient/1", None, swap),
        Assignment("dev-1", "Patient/2", swap, None),
        Assignment("dev-2", "Patient/2", None, swap),
        Assignment("dev-2", "Patient/1", swap, None),
    )
    rows = swapped_rooms("NG-1", "dev-1", "dev-2") + swapped_rooms("NG-2", "dev-2", "dev-1")
    result = gate(rows, resident(), resident("Patient/2", "NG-2"), assignments=assignments)
    assert all(a.status == Status.PASS and not a.checks for a in result.assessments)


def test_a_device_reassigned_mid_night_blocks():
    cut = datetime(2026, 4, 10, 2, 0, tzinfo=TZ)
    assignments = (Assignment("dev-1", "Patient/1", None, cut),)
    assessment, ids = only(gate(night() + history(), assignments=assignments))
    assert ids == ["DQ11"] and assessment.status == Status.BLOCKED
    assert "240 readings" in assessment.checks[0].message


def test_a_foreign_device_on_an_earlier_night_only_spoils_that_night():
    yesterday = TONIGHT - timedelta(days=1)
    rows = night() + [r for r in history() if r not in night(yesterday)]
    assessment, ids = only(gate(rows + night(yesterday, device="dev-9")))
    assert ids == [] and assessment.previous is None
    assert yesterday not in assessment.baseline.mornings


def test_conflicting_minutes_are_dropped_not_guessed():
    clash = Reading("dev-1", "NG-1", night()[0].ts, 30.0, 20.0)
    assessment, ids = only(gate(night() + history() + [clash]))
    assert ids == ["DQ12"] and assessment.tonight.rows_used == 479


def test_exact_repeats_and_blank_motion_are_not_conflicts():
    rows = night(motion=float("nan"))
    assert only(gate(rows + rows + history()))[1] == []


@pytest.mark.parametrize("oldest,usable", [(14, True), (15, False)])
def test_baseline_age_limit(oldest, usable):
    rows = night()
    for ago in (oldest, oldest - 1, oldest - 2):
        rows += night(TONIGHT - timedelta(days=ago))
    assessment, ids = only(gate(rows))
    assert (assessment.baseline is not None) is usable
    assert ids == ([] if usable else ["DQ08"])


@pytest.mark.parametrize(
    "value,unit,believed",
    [
        (50.0, "%", True),
        (100.0, "%", True),
        (49.9, "%", False),
        (100.1, "%", False),
        (0.91, "%", False),
        (95.0, "mm[Hg]", False),
        (float("nan"), "%", False),
    ],
)
def test_saturation_limits(value, unit, believed):
    assessment, ids = assess_vitals(vital("spo2", value, unit, 1))
    assert ("spo2" in assessment.vitals) is believed
    assert ids == ([] if believed else ["DQ13"])


def test_shared_record_numbers_are_separated_by_device():
    one, two = resident("Patient/1", "NG-1"), resident("Patient/2", "NG-1")
    rows = night() + night(device="dev-2")
    assignments = (
        Assignment("dev-1", "Patient/1", None, None),
        Assignment("dev-2", "Patient/2", None, None),
    )
    result = gate(rows, one, two, assignments=assignments)
    for assessment in result.assessments:
        assert [c.id for c in assessment.checks] == ["DQ06", "DQ08"]


def test_discharged_without_readings_is_skipped():
    result = gate(history(), resident(active=False))
    assert result.assessments == () and len(result.skipped) == 1


def test_unmatched_readings_are_reported_for_tonight_only():
    old = night(TONIGHT - timedelta(days=1), mrn="NG-403", device="dev-3")
    result = gate(night(mrn="NG-404", device="dev-4") + old)
    (unmatched,) = result.unmatched
    assert (unmatched.mrn, unmatched.devices, unmatched.rows) == ("NG-404", ("dev-4",), 480)
    assert "NG-404" not in unmatched.message
