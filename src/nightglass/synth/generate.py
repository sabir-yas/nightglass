"""Turn a scenario into sensor readings and FHIR resources. Seeded, so repeatable."""

import json
import random
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from nightglass import nights
from nightglass.fhir import builders
from nightglass.records import Reading, write_readings
from nightglass.synth.scenario import Night, Resident, Scenario

AS_OF_LOCAL = time(6, 30)
IMPLAUSIBLE_RR = 90.0
ADMITTED_DAYS_BEFORE = 30


def as_of_for(scenario: Scenario, tz: ZoneInfo) -> datetime:
    return datetime.combine(scenario.morning, AS_OF_LOCAL, tz)


def _mirrored(rng: random.Random, count: int, centre: int, spread: int) -> list[int]:
    """`count` integers in pairs centre-d and centre+d, so median and mean equal `centre`.

    d starts at 1 when possible, which keeps noisy nights from looking like a stuck sensor.
    """
    values = []
    for _ in range(count // 2):
        d = rng.randint(min(1, spread), spread)
        values += [centre - d, centre + d]
    values += [centre] * (count % 2)
    rng.shuffle(values)
    return values


def night_readings(
    rng: random.Random, night: Night, morning: date, tz: ZoneInfo, device: str, mrn: str
) -> list[Reading]:
    device = night.reading_device or device
    mrn = night.reading_mrn or mrn
    start, end = nights.window(morning, tz)
    total = nights.minutes(start, end)
    present = round(night.coverage * total)
    # Missing minutes form one gap, like a resident out of bed.
    gap_start = rng.randint(0, present)
    gap = total - present
    offsets = [i if i < gap_start else i + gap for i in range(present)]

    stuck: set[int] = set()
    if night.flatline_minutes:
        # A flat run must be consecutive minutes, so it cannot straddle the gap.
        length = night.flatline_minutes
        starts = [
            i
            for i in range(present - length + 1)
            if offsets[i + length - 1] - offsets[i] == length - 1
        ]
        if not starts:
            raise ValueError(f"no room for a {length} minute flat run")
        first = rng.choice(starts)
        stuck = set(range(first, first + length))
    # Bad rows are scattered through the rest of the night.
    others = [i for i in range(present) if i not in stuck]
    bad = set(rng.sample(others, round(night.implausible_fraction * present)))

    noisy = present - len(bad) - len(stuck)
    centre_rr = round(night.rr * 10)  # tenths, to keep the median exact
    rr_noise = iter(_mirrored(rng, noisy, centre_rr, 12))
    centre_motion = round(night.motion * 10)
    spread = min(60, centre_motion, 1000 - centre_motion)
    motion = iter(_mirrored(rng, present - len(bad), centre_motion, spread))

    readings = []
    for i, offset in enumerate(offsets):
        if i in bad:
            rr, movement = IMPLAUSIBLE_RR, night.motion
        else:
            rr = night.rr if i in stuck else next(rr_noise) / 10
            movement = next(motion) / 10
        stamp = (start + timedelta(minutes=offset)).astimezone(tz)
        readings.append(Reading(device, mrn, stamp.isoformat(), rr, movement))

    for original in readings[: night.conflicting_minutes]:
        readings.append(replace(original, rr=round(original.rr + 5, 1)))

    for i in range(night.future_rows):
        stamp = datetime.combine(morning, AS_OF_LOCAL, tz) + timedelta(minutes=i + 1)
        readings.append(Reading(device, mrn, stamp.isoformat(), night.rr, night.motion))
    return readings


def readings_for(scenario: Scenario, resident: Resident, tz: ZoneInfo) -> list[Reading]:
    readings = []
    for nights_ago in range(resident.prior_nights, -1, -1):
        age = nights_ago + (resident.gap_nights if nights_ago else 0)
        morning = scenario.morning - timedelta(days=age)
        # String seeds are hashed deterministically, so each night is stable on its own.
        rng = random.Random(f"{scenario.seed}:{resident.id}:{morning}")
        device = resident.earlier_device if nights_ago else None
        readings += night_readings(
            rng, resident.night(nights_ago), morning, tz, device or resident.device, resident.mrn
        )
    return readings


def resources_for(scenario: Scenario, tz: ZoneInfo) -> list[dict]:
    """FHIR resources in creation order: anything referenced comes before its referrer."""
    as_of = as_of_for(scenario, tz).astimezone(UTC)
    admitted = as_of - timedelta(days=ADMITTED_DAYS_BEFORE)
    # A resident who switched devices did so at noon before tonight.
    switched = datetime.combine(scenario.morning - timedelta(days=1), time(12), tz)
    device_ids = {
        device_id
        for r in scenario.residents
        for device_id in (r.device, r.earlier_device)
        if device_id
    }
    devices = [builders.device(f"{scenario.name}-{d}", d) for d in sorted(device_ids)]
    patients, rest = [], []
    for resident in scenario.residents:
        key = f"{scenario.name}-{resident.id}"
        patient = builders.patient(
            key, resident.mrn, resident.given, resident.family, resident.birth_date
        )
        patients.append(patient)
        subject = f"Patient/{key}"
        ended = as_of - timedelta(days=1) if resident.discharged else None
        rest.append(builders.encounter(f"{key}-stay", subject, admitted, ended))
        for number, text in enumerate(resident.conditions, 1):
            rest.append(builders.condition(f"{key}-condition-{number}", subject, text))
        if resident.comfort_care:
            rest.append(builders.comfort_care_flag(f"{key}-comfort-care", subject))
        uses = [(resident.device, admitted, None)]
        if resident.earlier_device:
            uses = [
                (resident.earlier_device, admitted, switched),
                (resident.device, switched, None),
            ]
        for number, (device_id, start, end) in enumerate(uses, 1):
            device_ref = f"Device/{scenario.name}-{device_id}"
            rest.append(
                builders.device_use(f"{key}-device-use-{number}", subject, device_ref, start, end)
            )
        for number, vital in enumerate(resident.vitals, 1):
            rest.append(
                builders.vital(
                    f"{key}-vital-{number}",
                    subject,
                    vital.kind,
                    vital.value,
                    vital.unit,
                    as_of - timedelta(hours=vital.hours_before),
                )
            )
        if resident.note:
            rest.append(
                builders.chart_note(
                    f"{key}-note", subject, resident.note, as_of - timedelta(hours=12)
                )
            )
    return patients + devices + rest


def generate(scenario: Scenario, tz: ZoneInfo, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    readings = [r for resident in scenario.residents for r in readings_for(scenario, resident, tz)]
    sensor, resources = out_dir / "sensor.csv", out_dir / "resources.json"
    write_readings(sensor, readings)
    resources.write_text(
        json.dumps(resources_for(scenario, tz), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return sensor, resources
