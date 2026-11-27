import random
from datetime import date, datetime, timedelta
from statistics import mean, median
from zoneinfo import ZoneInfo

import pytest

from nightglass import nights
from nightglass.records import read_readings, write_readings
from nightglass.synth.generate import generate, night_readings, readings_for
from nightglass.synth.scenario import Night, load_scenario

TZ = ZoneInfo("America/Denver")
DEMO = load_scenario("demo")


@pytest.mark.parametrize(
    "morning,length",
    [(date(2026, 4, 10), 480), (date(2026, 3, 8), 420), (date(2026, 11, 1), 540)],
    ids=["normal", "spring-forward", "fall-back"],
)
def test_night_length_follows_the_clock(morning, length):
    assert nights.minutes(*nights.window(morning, TZ)) == length
    readings = night_readings(random.Random(1), Night(), morning, TZ, "d", "m")
    assert len(readings) == length
    assert len({datetime.fromisoformat(r.ts) for r in readings}) == length


def test_last_completed_night():
    early = datetime(2026, 4, 10, 5, 59, tzinfo=TZ)
    done = datetime(2026, 4, 10, 6, 0, tzinfo=TZ)
    assert nights.last_completed_morning(early, TZ) == date(2026, 4, 9)
    assert nights.last_completed_morning(done, TZ) == date(2026, 4, 10)
    with pytest.raises(ValueError, match="offset"):
        nights.last_completed_morning(datetime(2026, 4, 10, 6, 0), TZ)  # noqa: DTZ001


def test_round1_rounds_halves_up():
    assert nights.round1(20.05) == 20.1
    assert nights.round1(-20.05) == -20.1


def _by_night(readings):
    """Group rows by the morning their night ends: 22:00 plus two hours is the next day."""
    grouped = {}
    for r in readings:
        morning = (datetime.fromisoformat(r.ts) + timedelta(hours=2)).date()
        grouped.setdefault(morning, []).append(r)
    return grouped


@pytest.mark.parametrize("resident", DEMO.residents, ids=lambda r: r.id)
def test_generated_medians_match_targets(resident):
    grouped = _by_night(readings_for(DEMO, resident, TZ))
    for nights_ago in range(resident.prior_nights + 1):
        target = resident.night(nights_ago)
        morning = DEMO.morning - timedelta(days=nights_ago)
        rows = grouped.get(morning, [])
        assert len(rows) == round(target.coverage * 480)
        if rows:
            assert nights.round1(median(r.rr for r in rows)) == target.rr
            assert mean(r.motion_index for r in rows) == pytest.approx(target.motion)


def _longest_flat_run(rows):
    longest = run = 1
    for before, after in zip(rows, rows[1:], strict=False):
        run = run + 1 if before.rr == after.rr else 1
        longest = max(longest, run)
    return longest


@pytest.mark.parametrize("seed", range(20))
def test_faults_keep_the_median(seed):
    night = Night(rr=21.0, coverage=0.9, flatline_minutes=45, implausible_fraction=0.1)
    rows = night_readings(random.Random(seed), night, date(2026, 4, 10), TZ, "d", "m")
    valid = [r for r in rows if r.rr <= 60]
    assert len(rows) == 432 and len(rows) - len(valid) == 43
    assert nights.round1(median(r.rr for r in valid)) == 21.0
    assert _longest_flat_run(rows) >= 45


@pytest.mark.parametrize("seed", range(20))
def test_normal_nights_are_never_flat(seed):
    rows = night_readings(random.Random(seed), Night(), date(2026, 4, 10), TZ, "d", "m")
    assert _longest_flat_run(rows) < 30


def test_generation_is_repeatable(tmp_path):
    first = generate(DEMO, TZ, tmp_path / "a")
    second = generate(DEMO, TZ, tmp_path / "b")
    for one, two in zip(first, second, strict=True):
        assert one.read_bytes() == two.read_bytes()


def test_csv_round_trip_and_bad_numbers(tmp_path):
    rows = readings_for(DEMO, DEMO.residents[0], TZ)
    path = tmp_path / "sensor.csv"
    write_readings(path, rows)
    assert read_readings(path) == rows
    path.write_text("device_id,mrn,ts,rr,motion_index\nd,m,t,,oops\n", encoding="utf-8")
    (bad,) = read_readings(path)
    assert bad.rr != bad.rr and bad.motion_index != bad.motion_index  # NaN
    path.write_text("device_id,mrn,ts,rr,motion_index\nd\n", encoding="utf-8")
    (short,) = read_readings(path)
    assert (short.mrn, short.ts) == ("", "")
    path.write_text("mrn,rr\nm,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected columns"):
        read_readings(path)
