"""Plain records passed between modules."""

import csv
from dataclasses import astuple, dataclass, fields
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class Reading:
    """One sensor CSV row. `ts` stays as received: the quality gate judges it."""

    device_id: str
    mrn: str
    ts: str
    rr: float
    motion_index: float


@dataclass(frozen=True)
class Vital:
    kind: str  # "spo2" or "temp"
    value: float
    unit: str
    taken: datetime | None  # None: the chart gives no exact time
    source: str  # e.g. "Observation/12"


@dataclass(frozen=True)
class Note:
    text: str  # untrusted chart text
    written: datetime | None
    source: str


@dataclass(frozen=True)
class Resident:
    ref: str  # "Patient/3"
    key: str  # synthetic id, the only identifier that goes into logs
    mrn: str
    given: str
    family: str
    birth_date: str
    active: bool  # has a stay in progress
    conditions: tuple[str, ...]
    comfort_care: bool
    notes: tuple[Note, ...]
    vitals: tuple[Vital, ...]
    condition_sources: tuple[str, ...] = ()  # same order as `conditions`
    comfort_care_source: str | None = None


@dataclass(frozen=True)
class Assignment:
    device_id: str  # as written in the sensor CSV
    resident_ref: str
    start: datetime | None
    end: datetime | None


@dataclass(frozen=True)
class Roster:
    residents: tuple[Resident, ...]
    assignments: tuple[Assignment, ...]


COLUMNS = [field.name for field in fields(Reading)]


def write_readings(path: Path, readings: list[Reading]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(astuple(reading) for reading in readings)


def _number(text: str | None) -> float:
    # A blank or garbled number becomes NaN, which fails every plausibility check.
    try:
        return float(text)
    except (TypeError, ValueError):
        return float("nan")


def read_readings(path: Path) -> list[Reading]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"{path}: expected columns {COLUMNS}, got {reader.fieldnames}")
        return [
            Reading(
                row["device_id"] or "",
                row["mrn"] or "",
                row["ts"] or "",
                _number(row["rr"]),
                _number(row["motion_index"]),
            )
            for row in reader
        ]
