"""Scenario files: who is in the building, what their nights look like, what is broken."""

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from nightglass.config import ROOT, Strict

SCENARIO_DIR = ROOT / "config" / "scenarios"


class Night(Strict):
    """Targets and injected faults for one night."""

    rr: float = Field(default=16.0, ge=6, le=55)
    motion: float = Field(default=20.0, ge=0, le=100)
    coverage: float = Field(default=1.0, ge=0, le=1)
    flatline_minutes: int = Field(default=0, ge=0)
    implausible_fraction: float = Field(default=0.0, ge=0, le=1)
    future_rows: int = Field(default=0, ge=0)
    conflicting_minutes: int = Field(default=0, ge=0)  # sent twice with different rates
    reading_device: str | None = None  # readings arrive from this device instead
    reading_mrn: str | None = None  # readings carry this record number instead


class NightChange(Strict):
    """Fields that differ from the resident's baseline night."""

    rr: float | None = None
    motion: float | None = None
    coverage: float | None = None
    flatline_minutes: int | None = None
    implausible_fraction: float | None = None
    future_rows: int | None = None
    conflicting_minutes: int | None = None
    reading_device: str | None = None
    reading_mrn: str | None = None


class Vital(Strict):
    kind: Literal["spo2", "temp"]
    value: float
    unit: str
    hours_before: float = 2.0


class Resident(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9-]+$")
    mrn: str
    given: str
    family: str
    birth_date: date
    device: str
    earlier_device: str | None = None  # used before tonight, if the resident switched
    discharged: bool = False
    comfort_care: bool = False
    conditions: tuple[str, ...] = ()
    note: str | None = None
    prior_nights: int = Field(default=7, ge=0)
    gap_nights: int = Field(default=0, ge=0)  # empty nights between the history and tonight
    baseline: Night = Night()
    history_rr: tuple[float, ...] | None = None  # oldest first, one per prior night
    previous: NightChange = NightChange()
    tonight: NightChange = NightChange()
    vitals: tuple[Vital, ...] = ()

    @model_validator(mode="after")
    def history_matches(self):
        if self.history_rr is not None and len(self.history_rr) != self.prior_nights:
            raise ValueError("history_rr needs one value per prior night")
        return self

    def night(self, nights_ago: int) -> Night:
        """0 is tonight, 1 the night before, up to `prior_nights`."""
        values = self.baseline.model_dump()
        if self.history_rr is not None and nights_ago > 0:
            values["rr"] = self.history_rr[-nights_ago]
        change = {0: self.tonight, 1: self.previous}.get(nights_ago)
        if change is not None:
            values.update(change.model_dump(exclude_none=True))
        return Night(**values)


class Scenario(Strict):
    name: str = Field(pattern=r"^[A-Za-z0-9-]+$")
    site: str
    morning: date  # the date on which "tonight" ends
    seed: int
    residents: tuple[Resident, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [resident.id for resident in self.residents]
        if len(ids) != len(set(ids)):
            raise ValueError("resident ids must be unique")
        return self


def load_scenario(name: str, directory: Path = SCENARIO_DIR) -> Scenario:
    text = (directory / f"{name}.yaml").read_text(encoding="utf-8")
    return Scenario.model_validate(yaml.safe_load(text))
