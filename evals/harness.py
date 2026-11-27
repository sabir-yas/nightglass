"""Run one deterministic case through the real path, offline.

Scenario -> generated resources -> fake FHIR server -> reader -> quality gate -> scoring.
"""

from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from nightglass.config import load_site
from nightglass.fhir.client import FhirClient
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.fhir.reader import read_roster
from nightglass.quality import Assessment, Status, assess
from nightglass.scoring import score
from nightglass.synth.generate import as_of_for, readings_for, resources_for
from nightglass.synth.scenario import Scenario

CASE_DIR = Path(__file__).parent / "cases"


def load_cases(name: str) -> list[dict]:
    return yaml.safe_load((CASE_DIR / f"{name}.yaml").read_text(encoding="utf-8"))


def scenario_for(case: dict, site_id: str) -> Scenario:
    residents = []
    for number, changes in enumerate(case.get("residents", [{}]), 1):
        defaults = {
            "id": f"res-{number}",
            "mrn": f"NG-{number:04}",
            "given": f"Case{number}",
            "family": "Resident",
            "birth_date": f"1940-01-{number:02}",
            "device": f"dev-{number}",
        }
        residents.append({**defaults, **changes})
    return Scenario.model_validate(
        {
            "name": "case",
            "site": site_id,
            "morning": "2026-04-10",
            "seed": 7,
            "residents": residents,
        }
    )


def assess_case(case: dict, site_id: str = "site_a") -> tuple[Assessment, ...]:
    scenario = scenario_for(case, site_id)
    tz = ZoneInfo(load_site(site_id).timezone)
    with FhirClient("http://fake/fhir", transport=FakeFhir().transport()) as client:
        load(client, resources_for(scenario, tz))
        roster = read_roster(client)
    readings = [r for resident in scenario.residents for r in readings_for(scenario, resident, tz)]
    return assess(roster, readings, as_of_for(scenario, tz), tz).assessments


def case_result(assessment: Assessment, site_id: str) -> dict:
    """Everything a case may expect, under the names the case files use."""
    temp, spo2 = assessment.vitals.get("temp"), assessment.vitals.get("spo2")
    result = {
        "status": str(assessment.status),
        "checks": [check.id for check in assessment.checks],
        "coverage": assessment.tonight.coverage,
        "rows_used": assessment.tonight.rows_used,
        "temp_c": temp.value if temp else None,
        "spo2": spo2.value if spo2 else None,
        "rules": [],
        "score": None,
        "band": None,
    }
    if assessment.status is not Status.BLOCKED:
        scored = score(assessment, load_site(site_id).thresholds)
        result |= {
            "rules": [rule.id for rule in scored.rules],
            "score": scored.points,
            "band": str(scored.band),
        }
    return result
