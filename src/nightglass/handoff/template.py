"""The handoff written by code, used by default and whenever a model draft is rejected.

It goes through the same verifier as a model draft.
"""

import json

from nightglass.facts import Fact
from nightglass.handoff.verify import MAX_CLAIM_CHARS, PLAIN


def _comparison(facts: dict[str, Fact], prefix: str, name: str, unit: str) -> tuple[str, list]:
    night = facts[f"F_{prefix}_NIGHT"]
    usual, delta = facts.get(f"F_{prefix}_BASELINE"), facts.get(f"F_{prefix}_DELTA")
    text = f"Overnight {name} was {night.value:g}{unit}"
    if not (usual and delta):
        return f"{text}.", [night.id]
    if delta.direction == "flat":
        return f"{text}; usual is {usual.value:g}{unit}.", [night.id, usual.id]
    text += f", {delta.direction} {delta.value:g}{unit} from a usual {usual.value:g}{unit}."
    return text, [night.id, delta.id, usual.id]


def _breathing(facts: dict[str, Fact]) -> tuple[str, list] | None:
    if "F_RR_NIGHT" not in facts:
        return None
    text, ids = _comparison(facts, "RR", "median breathing rate", "/min")
    if previous := facts.get("F_RR_PREVIOUS"):
        text += f" The night before it was {previous.value:g}/min."
        ids.append(previous.id)
    return text, ids


def _vitals(facts: dict[str, Fact]) -> tuple[str, list] | None:
    sentences, ids = [], []
    if spo2 := facts.get("F_SPO2"):
        sentences.append(f"Latest oxygen saturation was {spo2.value:g}%.")
        ids.append(spo2.id)
    if temp := facts.get("F_TEMP"):
        sentences.append(f"Latest temperature was {temp.value:g} {temp.unit}.")
        ids.append(temp.id)
    return (" ".join(sentences), ids) if ids else None


def _chart(facts: dict[str, Fact]) -> tuple[str, list] | None:
    """Comfort care, conditions and notes, as many as fit. Note text is never quoted."""
    parts = []
    if "F_COMFORT_CARE" in facts:
        parts.append(("Active comfort care flag.", "F_COMFORT_CARE"))
    if "F_NOTE_1" in facts:
        parts.append(("A chart note is on file for review.", "F_NOTE_1"))
    for fact in facts.values():
        if fact.id.startswith("F_CONDITION_") and set(fact.label) <= PLAIN:
            parts.append((f"{fact.label.rstrip('.')}.", fact.id))
    text, ids = "", []
    for sentence, fact_id in parts:
        longer = f"{text} {sentence}".strip()
        if len(longer) <= MAX_CLAIM_CHARS:
            text, ids = longer, [*ids, fact_id]
    return (text, ids) if ids else None


def template_draft(facts: tuple[Fact, ...]) -> str:
    by_id = {fact.id: fact for fact in facts}
    movement = (
        _comparison(by_id, "MOTION", "movement index", "") if "F_MOTION_NIGHT" in by_id else None
    )
    claims = [c for c in (_breathing(by_id), movement, _vitals(by_id), _chart(by_id)) if c]
    checks = ["recheck_vitals", "bedside_assessment"]
    checks += ["check_spo2"] if "F_SPO2" in by_id else []
    checks += ["check_temperature"] if "F_TEMP" in by_id else []
    return json.dumps(
        {
            "claims": [{"text": text, "fact_ids": ids} for text, ids in claims],
            "suggested_checks": checks,
        }
    )
