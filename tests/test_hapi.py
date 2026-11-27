"""Checks against a real HAPI server. Run with: docker compose up -d && pytest -m integration"""

import os

import httpx
import pytest

from nightglass.fhir.builders import SYNTH_ID
from nightglass.fhir.client import HEADERS, FhirClient
from nightglass.fhir.loader import load
from nightglass.fhir.reader import read_roster
from nightglass.quality import assess
from nightglass.synth.generate import as_of_for, resources_for
from tests.test_demo import DEMO, EXPECTED, READINGS, TZ, outcomes

pytestmark = pytest.mark.integration

BASE_URL = os.environ.get("FHIR_BASE_URL", "http://localhost:8080/fhir")
RESOURCES = resources_for(DEMO, TZ)


@pytest.fixture(scope="module")
def stored():
    """Load the demo twice, then read every resource back by its synthetic ID."""
    with FhirClient(BASE_URL) as client:
        load(client, RESOURCES)
        created_again, _ = load(client, RESOURCES)
        assert created_again == 0
        found = []
        for resource in RESOURCES:
            key = resource["identifier"][0]["value"]
            matches = client.search(resource["resourceType"], {"identifier": f"{SYNTH_ID}|{key}"})
            assert len(matches) == 1, f"{resource['resourceType']} {key}: {len(matches)}"
            found.append(matches[0])
    return found


def test_demo_loads_twice_without_duplicates(stored):
    assert len(stored) == len(RESOURCES)


def test_gate_reads_server_data_the_same_way(stored):
    with FhirClient(BASE_URL) as client:
        roster = read_roster(client)
    assert outcomes(assess(roster, READINGS, as_of_for(DEMO, TZ), TZ)) == EXPECTED


def test_resources_pass_server_validation(stored):
    problems = []
    with httpx.Client(headers=HEADERS, timeout=60) as http:
        for resource in stored:
            outcome = http.post(
                f"{BASE_URL}/{resource['resourceType']}/$validate", json=resource
            ).json()
            problems += [
                (resource["identifier"][0]["value"], issue.get("diagnostics"))
                for issue in outcome.get("issue", [])
                if issue["severity"] in ("error", "fatal")
            ]
    assert not problems
