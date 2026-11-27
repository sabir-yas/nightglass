"""Read the building's roster from FHIR into plain records."""

from collections import defaultdict
from datetime import datetime

from nightglass.fhir import builders
from nightglass.fhir.client import FhirClient
from nightglass.records import Assignment, Note, Resident, Roster, Vital

TAGGED = {"_tag": f"{builders.TAG_SYSTEM}|{builders.TAG_CODE}"}
VITAL_KINDS = {code: kind for kind, (code, _) in builders.VITAL_CODES.items()}
FINAL = {"final", "amended", "corrected"}


def _identifier(resource: dict, system: str) -> str:
    for identifier in resource.get("identifier", []):
        if identifier.get("system") == system:
            return identifier["value"]
    raise ValueError(f"{_ref(resource)} has no identifier in {system}")


def _ref(resource: dict) -> str:
    return f"{resource['resourceType']}/{resource.get('id')}"


def _has_code(concept: dict, system: str, code: str) -> bool:
    return any(
        c.get("system") == system and c.get("code") == code for c in concept.get("coding", [])
    )


def _instant(text: str, resource: dict) -> datetime:
    value = datetime.fromisoformat(text)
    if value.utcoffset() is None:
        raise ValueError(f"{_ref(resource)}: time {text!r} has no offset")
    return value


def _taken(observation: dict) -> datetime | None:
    """When it was measured, or None if the chart gives no time with a zone."""
    period = observation.get("effectivePeriod", {})
    text = (
        observation.get("effectiveDateTime")
        or observation.get("effectiveInstant")
        or period.get("end")
        or period.get("start")
    )
    if not text:
        return None
    value = datetime.fromisoformat(text)
    return value if value.utcoffset() is not None else None


def _order(when: datetime | None, source: str) -> tuple:
    return (when is not None, when.timestamp() if when else 0, source)


def _condition_name(condition: dict) -> str:
    concept = condition.get("code", {})
    codings = [c.get("display") or c.get("code") for c in concept.get("coding", [])]
    return next((name for name in [concept.get("text"), *codings] if name), "unnamed condition")


def read_roster(client: FhirClient) -> Roster:
    def fetch(resource_type: str) -> list[dict]:
        return client.search(resource_type, TAGGED)

    def by_subject(resources: list[dict]) -> dict[str, list[dict]]:
        grouped = defaultdict(list)
        for resource in resources:
            grouped[resource["subject"]["reference"]].append(resource)
        return grouped

    patients = fetch("Patient")
    stays = by_subject(fetch("Encounter"))
    conditions = by_subject(fetch("Condition"))
    flags = by_subject(fetch("Flag"))
    observations = by_subject(fetch("Observation"))
    devices = {_ref(d): _identifier(d, builders.DEVICE_ID) for d in fetch("Device")}

    residents = []
    for patient in patients:
        ref = _ref(patient)
        name = (patient.get("name") or [{}])[0]
        vitals, notes = [], []
        for observation in observations.get(ref, []):
            if observation["status"] not in FINAL:
                continue
            code = observation["code"]
            if _has_code(code, builders.CODES, builders.CHART_NOTE):
                if text := observation.get("valueString"):
                    notes.append(Note(text, _taken(observation), _ref(observation)))
                continue
            for loinc, kind in VITAL_KINDS.items():
                quantity = observation.get("valueQuantity", {})
                if _has_code(code, builders.LOINC, loinc) and "value" in quantity:
                    vitals.append(
                        Vital(
                            kind,
                            float(quantity["value"]),
                            quantity.get("code") or quantity.get("unit", ""),
                            _taken(observation),
                            _ref(observation),
                        )
                    )
        active_conditions = sorted(
            (_condition_name(c), _ref(c))
            for c in conditions.get(ref, [])
            if _has_code(c.get("clinicalStatus", {}), builders.CLINICAL, "active")
        )
        comfort = [
            _ref(flag)
            for flag in flags.get(ref, [])
            if flag["status"] == "active"
            and _has_code(flag["code"], builders.CODES, builders.COMFORT_CARE)
        ]
        residents.append(
            Resident(
                ref=ref,
                key=_identifier(patient, builders.SYNTH_ID),
                mrn=_identifier(patient, builders.MRN),
                given=" ".join(name.get("given", [])),
                family=name.get("family", ""),
                birth_date=patient.get("birthDate", ""),
                active=any(stay["status"] == "in-progress" for stay in stays.get(ref, [])),
                conditions=tuple(text for text, _ in active_conditions),
                condition_sources=tuple(source for _, source in active_conditions),
                comfort_care=bool(comfort),
                comfort_care_source=comfort[0] if comfort else None,
                notes=tuple(sorted(notes, key=lambda n: _order(n.written, n.source))),
                vitals=tuple(sorted(vitals, key=lambda v: _order(v.taken, v.source))),
            )
        )

    assignments = []
    for use in fetch("DeviceUseStatement"):
        if use["status"] not in {"active", "completed"}:
            continue
        period = use.get("timingPeriod", {})
        start, end = (
            _instant(period[edge], use) if edge in period else None for edge in ("start", "end")
        )
        device_id = devices[use["device"]["reference"]]
        assignments.append(Assignment(device_id, use["subject"]["reference"], start, end))

    return Roster(tuple(sorted(residents, key=lambda r: r.key)), tuple(assignments))
