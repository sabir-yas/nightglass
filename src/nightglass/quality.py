"""The data quality gate: nightly values, baseline, and checks DQ01-DQ10.

A BLOCKED resident is never scored. Every problem found is reported in plain language
because that text ends up on the follow-up task.
"""

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from itertools import combinations
from statistics import mean, median
from zoneinfo import ZoneInfo

from nightglass import nights
from nightglass.nights import round1
from nightglass.records import Assignment, Reading, Resident, Roster, Vital

MIN_COVERAGE = 0.60
GOOD_COVERAGE = 0.80
FLAT_MINUTES = 30
RR_RANGE = (4.0, 60.0)
MAX_IMPLAUSIBLE_PERCENT = 5
BASELINE_NIGHTS = 7
MIN_BASELINE_NIGHTS = 3
TEMP_RANGE_C = (30.0, 45.0)
VITAL_MAX_AGE = timedelta(hours=24)
# A prior night with any of these is left out of the baseline.
UNUSABLE = frozenset({"DQ01", "DQ02", "DQ03", "DQ04", "DQ10"})
VITAL_NAMES = {"spo2": "oxygen saturation", "temp": "temperature"}


class Status(StrEnum):
    PASS = "PASS"
    DEGRADED = "DEGRADED"
    BLOCKED = "BLOCKED"


_SEVERITY = [Status.PASS, Status.DEGRADED, Status.BLOCKED]


@dataclass(frozen=True)
class Check:
    id: str
    effect: Status  # PASS means a note only
    message: str


@dataclass(frozen=True)
class Night:
    morning: date
    rr: float | None  # median of valid minutes, one decimal
    motion: float | None  # mean over valid minutes
    coverage: float
    rows_used: int
    checks: tuple[Check, ...]

    @property
    def usable_for_baseline(self) -> bool:
        return not any(check.id in UNUSABLE for check in self.checks)


@dataclass(frozen=True)
class Baseline:
    rr: float
    motion: float | None
    mornings: tuple[date, ...]


@dataclass(frozen=True)
class Assessment:
    resident: Resident
    status: Status
    checks: tuple[Check, ...]
    tonight: Night
    history: tuple[Night, ...]  # prior nights with any readings, newest first
    baseline: Baseline | None
    previous: Night | None  # the night right before tonight, only if usable
    vitals: dict[str, Vital]  # newest usable value per kind; temperature in Cel


@dataclass(frozen=True)
class GateResult:
    assessments: tuple[Assessment, ...]
    skipped: tuple[Resident, ...]  # discharged, with no readings tonight
    unmatched_mrns: tuple[str, ...]  # readings that belong to no patient


# --- one night ---------------------------------------------------------------------


@dataclass
class _Rows:
    accepted: list[tuple[datetime, Reading]]
    rejected: int = 0  # unusable timestamp


def _morning_of(local: datetime) -> date | None:
    """The night a wall-clock time falls in, or None for daytime."""
    if local.time() >= nights.NIGHT_START:
        return local.date() + timedelta(days=1)
    return local.date() if local.time() < nights.NIGHT_END else None


def _split(readings: list[Reading], as_of: datetime, tz: ZoneInfo) -> dict[date, _Rows]:
    tonight = nights.last_completed_morning(as_of, tz)
    split: dict[date, _Rows] = defaultdict(lambda: _Rows([]))
    for reading in readings:
        try:
            stamp = datetime.fromisoformat(reading.ts)
        except ValueError:
            stamp = None
        # Years at the very edge of the calendar overflow date arithmetic.
        if stamp is None or not 1 < stamp.year < 9999:
            split[tonight].rejected += 1
        elif stamp.utcoffset() is None:
            # It cannot be placed for certain. Charge it to the night its wall clock
            # suggests, and to tonight if that is not an earlier night.
            morning = _morning_of(stamp)
            split[morning if morning and morning < tonight else tonight].rejected += 1
        elif stamp > as_of:
            split[tonight].rejected += 1
        else:
            morning = _morning_of(stamp.astimezone(tz))
            if morning and morning <= tonight:
                split[morning].accepted.append((stamp.astimezone(UTC), reading))
    return split


def _longest_flat_run(per_minute: dict[datetime, Reading]) -> int:
    longest = run = 0
    previous: tuple[datetime, float] | None = None
    for minute in sorted(per_minute):
        rr = per_minute[minute].rr
        continues = previous == (minute - timedelta(minutes=1), rr)
        run = run + 1 if continues else 1
        longest = max(longest, run)
        previous = (minute, rr)
    return longest


def _night(morning: date, rows: _Rows, tz: ZoneInfo) -> Night:
    per_minute: dict[datetime, Reading] = {}
    implausible = 0
    for stamp, reading in sorted(rows.accepted, key=lambda row: row[0]):
        if RR_RANGE[0] <= reading.rr <= RR_RANGE[1]:  # False for NaN
            # ponytail: a repeated minute keeps its first value; add a check if it matters.
            per_minute.setdefault(stamp.replace(second=0, microsecond=0), reading)
        else:
            implausible += 1
    coverage = len(per_minute) / nights.minutes(*nights.window(morning, tz))
    received = len(rows.accepted) + rows.rejected

    checks = []
    percent = math.floor(coverage * 100)
    if coverage < MIN_COVERAGE:
        message = f"Only {percent}% of the night has usable breathing data; 60% is the minimum."
        checks.append(Check("DQ01", Status.BLOCKED, message))
    elif coverage < GOOD_COVERAGE:
        message = f"Only {percent}% of the night has usable breathing data."
        checks.append(Check("DQ02", Status.DEGRADED, message))
    flat = _longest_flat_run(per_minute)
    if flat >= FLAT_MINUTES:
        message = f"The breathing rate did not change for {flat} minutes; check the sensor."
        checks.append(Check("DQ03", Status.BLOCKED, message))
    if implausible * 100 > MAX_IMPLAUSIBLE_PERCENT * received:
        message = f"{implausible} of {received} readings had an impossible breathing rate."
        checks.append(Check("DQ04", Status.DEGRADED, message))
    if rows.rejected:
        message = f"{rows.rejected} readings had a missing time zone or a future time."
        checks.append(Check("DQ10", Status.DEGRADED, message))

    rr = motion = None
    if per_minute:
        rr = round1(median(Decimal(str(r.rr)) for r in per_minute.values()))
        moves = [r.motion_index for r in per_minute.values() if 0 <= r.motion_index <= 100]
        motion = mean(moves) if moves else None
    return Night(morning, rr, motion, coverage, len(per_minute), tuple(checks))


def _baseline(history: tuple[Night, ...]) -> Baseline | None:
    usable = [night for night in history if night.usable_for_baseline][:BASELINE_NIGHTS]
    if len(usable) < MIN_BASELINE_NIGHTS:
        return None
    moves = [night.motion for night in usable if night.motion is not None]
    return Baseline(
        rr=round1(median(Decimal(str(night.rr)) for night in usable)),
        motion=median(moves) if moves else None,
        mornings=tuple(night.morning for night in usable),
    )


# --- vitals, identity, devices -----------------------------------------------------


def _celsius(vital: Vital) -> float | None:
    """Temperature in Cel, or None if the value or unit cannot be believed."""
    convert = {"Cel": lambda v: v, "[degF]": lambda v: (v - 32) * 5 / 9}.get(vital.unit)
    if convert is None or not math.isfinite(vital.value):
        return None
    value = round1(convert(vital.value))
    return value if TEMP_RANGE_C[0] <= value <= TEMP_RANGE_C[1] else None


def _vitals(resident: Resident, as_of: datetime) -> tuple[dict[str, Vital], list[Check]]:
    chosen: dict[str, Vital] = {}
    checks: list[Check] = []
    for kind, name in VITAL_NAMES.items():
        known = sorted(
            (v for v in resident.vitals if v.kind == kind and v.taken <= as_of),
            key=lambda v: v.taken,
            reverse=True,
        )
        recent = [v for v in known if as_of - v.taken <= VITAL_MAX_AGE]
        if known and not recent:
            message = f"The newest {name} is more than 24 hours old and was not used."
            checks.append(Check("DQ09", Status.PASS, message))
        for vital in recent:
            if kind == "temp":
                value = _celsius(vital)
                if value is None:
                    message = (
                        f"A temperature of {vital.value} {vital.unit} is not believable "
                        "and was not used."
                    )
                    checks.append(Check("DQ05", Status.DEGRADED, message))
                    continue  # fall back to an older reading within 24 hours
                vital = Vital(kind, value, "Cel", vital.taken, vital.source)
            elif not math.isfinite(vital.value):
                continue
            chosen[kind] = vital
            break
    return chosen, checks


def _duplicate_identities(residents: tuple[Resident, ...]) -> dict[str, list[Check]]:
    found: dict[str, list[Check]] = defaultdict(list)
    keys = {
        "medical record number": lambda r: r.mrn.strip().casefold(),
        "name and birth date": lambda r: (
            r.family.strip().casefold(),
            r.given.strip().casefold(),
            r.birth_date,
        ),
    }
    for label, key in keys.items():
        groups = defaultdict(list)
        for resident in residents:
            groups[key(resident)].append(resident)
        for group in groups.values():
            if len(group) > 1:
                for resident in group:
                    message = f"Another patient record has the same {label}."
                    found[resident.ref].append(Check("DQ06", Status.BLOCKED, message))
    return found


def _overlaps(one: Assignment, two: Assignment, windows: list[tuple]) -> bool:
    start = max((a.start for a in (one, two) if a.start), default=None)
    end = min((a.end for a in (one, two) if a.end), default=None)
    for window_start, window_end in windows:
        low = max(start, window_start) if start else window_start
        high = min(end, window_end) if end else window_end
        if low < high:
            return True
    return False


def _shared_devices(
    assignments: tuple[Assignment, ...], mornings: dict[str, set[date]], tz: ZoneInfo
) -> dict[str, list[Check]]:
    found: dict[str, list[Check]] = defaultdict(list)
    by_device = defaultdict(list)
    for assignment in assignments:
        by_device[assignment.device_id].append(assignment)
    for device_id, group in by_device.items():
        for one, two in combinations(group, 2):
            if one.resident_ref == two.resident_ref:
                continue
            relevant = mornings.get(one.resident_ref, set()) | mornings.get(two.resident_ref, set())
            if _overlaps(one, two, [nights.window(m, tz) for m in relevant]):
                message = f"Device {device_id} is assigned to two residents at the same time."
                for ref in (one.resident_ref, two.resident_ref):
                    check = Check("DQ07", Status.BLOCKED, message)
                    if check not in found[ref]:
                        found[ref].append(check)
    return found


# --- the gate ----------------------------------------------------------------------


def assess(roster: Roster, readings: list[Reading], as_of: datetime, tz: ZoneInfo) -> GateResult:
    tonight_morning = nights.last_completed_morning(as_of, tz)
    by_mrn: dict[str, list[Reading]] = defaultdict(list)
    for reading in readings:
        by_mrn[reading.mrn].append(reading)

    measured = {}
    for resident in roster.residents:
        split = _split(by_mrn.get(resident.mrn, []), as_of, tz)
        has_tonight = tonight_morning in split
        tonight = _night(tonight_morning, split.get(tonight_morning, _Rows([])), tz)
        history = tuple(
            _night(morning, split[morning], tz)
            for morning in sorted(split, reverse=True)
            if morning < tonight_morning
        )
        measured[resident.ref] = (has_tonight, tonight, history, _baseline(history))

    mornings = {
        ref: {tonight_morning, *(baseline.mornings if baseline else ())}
        for ref, (_, _, _, baseline) in measured.items()
    }
    identity = _duplicate_identities(roster.residents)
    devices = _shared_devices(roster.assignments, mornings, tz)

    assessments, skipped = [], []
    for resident in roster.residents:
        has_tonight, tonight, history, baseline = measured[resident.ref]
        if not resident.active and not has_tonight:
            skipped.append(resident)
            continue
        checks = list(tonight.checks)
        checks += identity.get(resident.ref, [])
        checks += devices.get(resident.ref, [])
        if not resident.active:
            message = "Readings arrived for a resident with no active stay."
            checks.append(Check("DQ07", Status.BLOCKED, message))
        if baseline is None:
            message = "Fewer than 3 earlier nights are usable, so there is no baseline."
            checks.append(Check("DQ08", Status.DEGRADED, message))
        vitals, vital_checks = _vitals(resident, as_of)
        checks += vital_checks
        checks.sort(key=lambda check: check.id)
        yesterday = tonight_morning - timedelta(days=1)
        previous = next(
            (n for n in history if n.morning == yesterday and n.usable_for_baseline), None
        )
        status = max((c.effect for c in checks), key=_SEVERITY.index, default=Status.PASS)
        assessments.append(
            Assessment(
                resident, status, tuple(checks), tonight, history, baseline, previous, vitals
            )
        )

    known = {resident.mrn for resident in roster.residents}
    return GateResult(tuple(assessments), tuple(skipped), tuple(sorted(set(by_mrn) - known)))
