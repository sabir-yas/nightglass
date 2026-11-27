"""Plain records passed between modules."""

import csv
from dataclasses import astuple, dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class Reading:
    """One sensor CSV row. `ts` stays as received: the quality gate judges it."""

    device_id: str
    mrn: str
    ts: str
    rr: float
    motion_index: float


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
                row["device_id"],
                row["mrn"],
                row["ts"] or "",
                _number(row["rr"]),
                _number(row["motion_index"]),
            )
            for row in reader
        ]
