"""Rules R1-R6 and score bands.

A placeholder score that is not clinically validated. It exists so the rest of the
pipeline has something real to check, route and explain.
"""

from dataclasses import dataclass
from enum import StrEnum

from nightglass.config import Thresholds
from nightglass.nights import round1
from nightglass.quality import Assessment, Status

DISCLAIMER = "Demo score, not clinically validated."
# A ratio of exactly 0.5 can compute as 0.49999999999999994.
RATIO_TOLERANCE = 1e-9


class Band(StrEnum):
    NONE = "none"
    WATCH = "watch"
    ESCALATE = "escalate"


@dataclass(frozen=True)
class Rule:
    id: str
    points: int
    summary: str  # plain language, for the task note


@dataclass(frozen=True)
class Score:
    points: int
    band: Band
    rules: tuple[Rule, ...]


def _rules(assessment: Assessment, limits: Thresholds):
    rr, motion = assessment.tonight.rr, assessment.tonight.motion
    baseline, previous = assessment.baseline, assessment.previous

    if rr is not None and baseline:
        delta = round1(rr - baseline.rr)
        if delta >= limits.rr_delta:
            yield Rule("R1", 2, f"Breathing rate is {delta}/min above this resident's usual.")
            if previous and round1(previous.rr - baseline.rr) >= limits.rr_delta:
                yield Rule("R2", 1, "Breathing rate was also raised the night before.")
    if rr is not None and rr >= limits.rr_absolute:
        yield Rule("R3", 2, f"Breathing rate of {rr}/min is at or above {limits.rr_absolute}.")
    if motion is not None and baseline and baseline.motion:
        change = abs(motion - baseline.motion) / baseline.motion
        if change >= limits.motion_ratio - RATIO_TOLERANCE:
            yield Rule("R4", 1, "Overnight movement changed sharply from usual.")
    spo2 = assessment.vitals.get("spo2")
    if spo2 and spo2.value <= limits.spo2_low:
        yield Rule("R5", 2, f"Oxygen saturation of {spo2.value:g}% is low.")
    temp = assessment.vitals.get("temp")
    if temp and temp.value >= limits.temp_high_c:
        yield Rule("R6", 1, f"Temperature of {temp.value} Cel is raised.")


def score(assessment: Assessment, limits: Thresholds) -> Score:
    if assessment.status is Status.BLOCKED:
        raise ValueError(f"{assessment.resident.key} is blocked and must not be scored")
    rules = tuple(_rules(assessment, limits))
    points = sum(rule.points for rule in rules)
    if points >= limits.escalate_at:
        band = Band.ESCALATE
    elif points >= limits.watch_at:
        band = Band.WATCH
    else:
        band = Band.NONE
    return Score(points, band, rules)
