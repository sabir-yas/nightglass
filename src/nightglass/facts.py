"""The evidence bundle: everything the language model is allowed to see.

Code decides every number and direction. Chart text is untrusted: a note goes in `value`
only, and a condition name is repeated only if it reads like a name. A claim may repeat
such a name whole (`quote`), never borrow single words or numbers from it.
"""

import re
from dataclasses import dataclass

from nightglass.nights import round1
from nightglass.quality import Assessment, Status


@dataclass(frozen=True)
class Fact:
    id: str
    label: str
    value: float | str | None = None
    unit: str | None = None
    direction: str | None = None  # "up", "down", "flat" or None
    source: str | None = None  # the FHIR resource it came from
    quote: str | None = None  # chart text a claim may repeat, whole and unchanged


# One short noun phrase: no sentence punctuation, line breaks or markup.
_NAME = re.compile(r"[A-Za-z][A-Za-zÀ-ÖØ-öø-ÿ0-9 '’(),/\[\]-]{0,59}")
# Words that would turn a "name" into reassurance or an instruction.
_NOT_A_NAME = re.compile(
    r"\b(?:no|not|never|none|stable|normal|resolved|improv\w*|give|apply|administer|"
    r"increase|titrate|start|stop|hold|discontinue|call|send|transfer|notify|now|today|"
    r"tonight|immediately|urgently|asap|hospital\w*)\b",
    re.IGNORECASE,
)


def _condition(number: int, name: str, source: str | None) -> Fact:
    shown = bool(_NAME.fullmatch(name)) and not _NOT_A_NAME.search(name)
    label = f"Condition on chart: {name if shown else 'see the chart for its name'}"
    fact_id = f"F_CONDITION_{number}"
    return Fact(fact_id, label, source=source, quote=name if shown else None)


def _direction(change: float) -> str:
    return "up" if change > 0 else "down" if change < 0 else "flat"


def _trend(prefix: str, name: str, unit: str | None, night: float, usual: float | None):
    """Tonight's value, and with a baseline the usual value and the size of the change."""
    night = round1(night)
    if usual is None:
        yield Fact(f"F_{prefix}_NIGHT", f"Overnight {name}", night, unit)
        return
    usual = round1(usual)
    change = round1(night - usual)
    direction = _direction(change)
    yield Fact(f"F_{prefix}_NIGHT", f"Overnight {name}", night, unit, direction)
    yield Fact(f"F_{prefix}_BASELINE", f"Usual overnight {name}", usual, unit)
    label = f"Change in {name} from usual"
    yield Fact(f"F_{prefix}_DELTA", label, abs(change), unit, direction)


def _facts(assessment: Assessment):
    resident, tonight, baseline = assessment.resident, assessment.tonight, assessment.baseline
    if tonight.rr is not None:
        usual = baseline.rr if baseline else None
        yield from _trend("RR", "median breathing rate", "/min", tonight.rr, usual)
        previous = assessment.previous
        if previous and previous.rr is not None and baseline:
            yield Fact(
                "F_RR_PREVIOUS",
                "Median breathing rate the night before",
                previous.rr,
                "/min",
                _direction(round1(previous.rr - baseline.rr)),
            )
    if tonight.motion is not None:
        usual = baseline.motion if baseline else None
        yield from _trend("MOTION", "movement index", None, tonight.motion, usual)
    for kind, fact_id, label in (
        ("spo2", "F_SPO2", "Latest oxygen saturation"),
        ("temp", "F_TEMP", "Latest temperature"),
    ):
        if vital := assessment.vitals.get(kind):
            yield Fact(fact_id, label, vital.value, vital.unit, source=vital.source)
    for number, condition in enumerate(resident.conditions, 1):
        sources = resident.condition_sources
        source = sources[number - 1] if sources else None
        yield _condition(number, condition, source)
    if resident.comfort_care:
        source = resident.comfort_care_source
        yield Fact("F_COMFORT_CARE", "Active comfort care flag", source=source)
    for number, note in enumerate(resident.notes, 1):
        yield Fact(f"F_NOTE_{number}", "Chart note", note.text, source=note.source)


def build_facts(assessment: Assessment) -> tuple[Fact, ...]:
    if assessment.status is Status.BLOCKED:
        raise ValueError(f"{assessment.resident.key} is blocked and gets no facts")
    return tuple(_facts(assessment))
