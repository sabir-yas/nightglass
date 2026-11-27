"""The demo scenario tells the story docs/SPEC.md describes."""

from collections import Counter
from zoneinfo import ZoneInfo

from nightglass.fhir.client import FhirClient
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.fhir.reader import read_roster
from nightglass.quality import assess
from nightglass.synth.generate import as_of_for, readings_for, resources_for
from nightglass.synth.scenario import load_scenario

TZ = ZoneInfo("America/Denver")
DEMO = load_scenario("demo")
READINGS = [r for resident in DEMO.residents for r in readings_for(DEMO, resident, TZ)]


def assessed():
    with FhirClient("http://fake/fhir", transport=FakeFhir().transport()) as client:
        load(client, resources_for(DEMO, TZ))
        roster = read_roster(client)
    return assess(roster, READINGS, as_of_for(DEMO, TZ), TZ)


EXPECTED = {
    "demo-res-001": ("PASS", []),
    "demo-res-002": ("PASS", []),
    "demo-res-003": ("PASS", []),
    "demo-res-004": ("PASS", []),
    "demo-res-005": ("BLOCKED", ["DQ01"]),
    "demo-res-006": ("BLOCKED", ["DQ01", "DQ07"]),
    "demo-res-007": ("BLOCKED", ["DQ07"]),
    "demo-res-008": ("PASS", []),
}


def outcomes(result):
    return {a.resident.key: (str(a.status), [c.id for c in a.checks]) for a in result.assessments}


def test_quality_outcomes():
    result = assessed()
    assert outcomes(result) == EXPECTED
    assert result.skipped == () and result.unmatched_mrns == ()


def test_one_device_never_reports_two_residents_in_the_same_minute():
    seen = Counter((r.device_id, r.ts) for r in READINGS)
    assert max(seen.values()) == 1
