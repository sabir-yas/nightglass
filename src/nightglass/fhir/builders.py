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
