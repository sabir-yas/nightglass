"""FHIR R4 resources as plain dicts. Shapes are checked against HAPI's $validate.

Every resource carries a synthetic ID, which makes repeated loads safe, and a
`synthetic` tag, which keeps demo data identifiable on any server.
"""

from datetime import date, datetime

SYNTH_ID = "urn:nightglass:synth-id"
MRN = "urn:nightglass:mrn"
DEVICE_ID = "urn:nightglass:device-id"
CODES = "urn:nightglass:codes"
CLINICAL = "http://terminology.hl7.org/CodeSystem/condition-clinical"
TAG_SYSTEM = "urn:nightglass"
TAG_CODE = "synthetic"
LOINC = "http://loinc.org"
UCUM = "http://unitsofmeasure.org"

COMFORT_CARE = "comfort-care"
CHART_NOTE = "chart-note"
VITAL_CODES = {
    "spo2": ("59408-5", "Oxygen saturation by pulse oximetry"),
    "temp": ("8310-5", "Body temperature"),
}


def _base(resource_type: str, key: str, **fields) -> dict:
    return {
        "resourceType": resource_type,
        "meta": {"tag": [{"system": TAG_SYSTEM, "code": TAG_CODE}]},
        "identifier": [{"system": SYNTH_ID, "value": key}],
        **fields,
    }


def _concept(system: str, code: str, display: str | None = None) -> dict:
    coding = {"system": system, "code": code}
    if display:
        coding["display"] = display
    return {"coding": [coding]}


def _period(start: datetime, end: datetime | None) -> dict:
    period = {"start": start.isoformat()}
    if end:
        period["end"] = end.isoformat()
    return period


def patient(key: str, mrn: str, given: str, family: str, birth_date: date) -> dict:
    resource = _base(
        "Patient",
        key,
        name=[{"family": family, "given": [given]}],
        birthDate=birth_date.isoformat(),
    )
    resource["identifier"].append({"system": MRN, "value": mrn})
    return resource


def device(key: str, device_id: str) -> dict:
    resource = _base("Device", key, status="active")
    resource["identifier"].append({"system": DEVICE_ID, "value": device_id})
    return resource


def encounter(key: str, subject: str, start: datetime, end: datetime | None) -> dict:
    return _base(
        "Encounter",
        key,
        status="finished" if end else "in-progress",
        **{
            "class": {
                "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                "code": "IMP",
            }
        },
        subject={"reference": subject},
        period=_period(start, end),
    )


def condition(key: str, subject: str, text: str) -> dict:
    return _base(
        "Condition",
        key,
        clinicalStatus=_concept(CLINICAL, "active"),
        code={"text": text},
        subject={"reference": subject},
    )


def comfort_care_flag(key: str, subject: str) -> dict:
    return _base(
        "Flag",
        key,
        status="active",
        code=_concept(CODES, COMFORT_CARE, "Comfort care"),
        subject={"reference": subject},
    )


def device_use(
    key: str, subject: str, device_ref: str, start: datetime, end: datetime | None
) -> dict:
    return _base(
        "DeviceUseStatement",
        key,
        status="completed" if end else "active",
        subject={"reference": subject},
        device={"reference": device_ref},
        timingPeriod=_period(start, end),
    )


def vital(key: str, subject: str, kind: str, value: float, unit: str, taken: datetime) -> dict:
    code, display = VITAL_CODES[kind]
    return _base(
        "Observation",
        key,
        status="final",
        category=[
            _concept("http://terminology.hl7.org/CodeSystem/observation-category", "vital-signs")
        ],
        code=_concept(LOINC, code, display),
        subject={"reference": subject},
        effectiveDateTime=taken.isoformat(),
        valueQuantity={"value": value, "unit": unit, "system": UCUM, "code": unit},
    )


NIGHTLY = {
    "rr": (LOINC, "9279-1", "Respiratory rate", "/min", "Median of valid overnight minutes"),
    "motion": (CODES, "motion-index", "Movement index", "{index}", "Mean of valid minutes"),
}


def nightly(
    key: str,
    subject: str,
    kind: str,
    value: float,
    start: datetime,
    end: datetime,
    derived_from: tuple[str, ...] = (),
) -> dict:
    """A value computed from sensor minutes, so a handoff claim has something to cite."""
    system, code, display, unit, method = NIGHTLY[kind]
    resource = _base(
        "Observation",
        key,
        status="final",
        category=[
            _concept("http://terminology.hl7.org/CodeSystem/observation-category", "vital-signs")
        ],
        code=_concept(system, code, display),
        subject={"reference": subject},
        effectivePeriod=_period(start, end),
        method={"text": method},
        valueQuantity={"value": value, "unit": unit, "system": UCUM, "code": unit},
    )
    if derived_from:
        resource["derivedFrom"] = [{"reference": ref} for ref in derived_from]
    return resource


def risk_assessment(
    key: str,
    subject: str,
    occurred: datetime,
    band: str,
    points: int,
    rules: tuple[str, ...],
    basis: tuple[str, ...],
    disclaimer: str,
) -> dict:
    resource = _base(
        "RiskAssessment",
        key,
        status="final",
        subject={"reference": subject},
        occurrenceDateTime=occurred.isoformat(),
        method={"text": f"Demo rules R1-R6. {disclaimer}"},
        prediction=[
            {
                "outcome": {"text": f"Demo band: {band} (score {points})"},
                "rationale": f"Rules fired: {', '.join(rules) or 'none'}",
            }
        ],
        note=[{"text": disclaimer}],
    )
    if basis:
        resource["basis"] = [{"reference": ref} for ref in basis]
    return resource


TASK_ID = "urn:nightglass:task"  # unique per task
TASK_KEY = "urn:nightglass:task-key"  # shared by tasks about the same thing
NIGHT_DATE = "night-date"


def night_input(night: date) -> dict:
    return {"type": _concept(CODES, NIGHT_DATE), "valueDate": night.isoformat()}


def task(
    task_id: str,
    task_key: str,
    kind: str,
    subject: str | None,
    focus: str | None,
    owner: str,
    priority: str,
    description: str,
    note: str,
    night: date,
    written: datetime,
) -> dict:
    resource = _base(
        "Task",
        task_id,
        status="requested",
        intent="order",
        priority=priority,
        code=_concept(CODES, kind),
        description=description,
        authoredOn=written.isoformat(),
        lastModified=written.isoformat(),
        owner={"display": owner},
        note=[{"time": written.isoformat(), "text": note}],
        input=[night_input(night)],
    )
    resource["identifier"] += [
        {"system": TASK_ID, "value": task_id},
        {"system": TASK_KEY, "value": task_key},
    ]
    if subject:
        resource["for"] = {"reference": subject}
    if focus:
        resource["focus"] = {"reference": focus}
    return resource


def chart_note(key: str, subject: str, text: str, written: datetime) -> dict:
    return _base(
        "Observation",
        key,
        status="final",
        code=_concept(CODES, CHART_NOTE, "Chart note"),
        subject={"reference": subject},
        effectiveDateTime=written.isoformat(),
        valueString=text,
    )
