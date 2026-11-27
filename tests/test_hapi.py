"""Checks against a real HAPI server. Run with: docker compose up -d && pytest -m integration"""

import json
import os
from collections import Counter

import httpx
import pytest

from nightglass import pipeline
from nightglass.config import load_site
from nightglass.fhir.builders import SYNTH_ID, TAG_CODE, TAG_SYSTEM, TASK_KEY
from nightglass.fhir.client import HEADERS, FhirClient, FhirError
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


def test_pipeline_writes_tasks_once(stored):
    """Two runs on a real server: one open task per problem, and the second changes nothing."""
    site, as_of = load_site(DEMO.site), as_of_for(DEMO, TZ)
    with FhirClient(BASE_URL) as client:
        pipeline.run(client, site, as_of, READINGS)
        tasks = client.search("Task", {"_tag": f"{TAG_SYSTEM}|{TAG_CODE}"})
        second = pipeline.run(client, site, as_of, READINGS)
        again = client.search("Task", {"_tag": f"{TAG_SYSTEM}|{TAG_CODE}"})
    written = [e["task"] for e in second["residents"] if e["task"]]
    assert [t["action"] for t in written] == ["unchanged"] * 6
    # The server may hold tasks from other runs, so check these six and the dedupe keys.
    assert {t["ref"] for t in written} <= {f"Task/{t['id']}" for t in tasks}
    keys = Counter(i["value"] for t in tasks for i in t["identifier"] if i["system"] == TASK_KEY)
    assert len({t["ref"] for t in written}) == 6 and max(keys.values()) == 1
    assert json.dumps(again, sort_keys=True) == json.dumps(tasks, sort_keys=True)


def test_an_open_task_is_updated_on_a_real_server(stored):
    """A version-checked update, which the fake server only imitates."""
    with FhirClient(BASE_URL) as client:
        task = client.search("Task", {"_tag": f"{TAG_SYSTEM}|{TAG_CODE}"})[0]
        client.update({**task, "status": "accepted"})
        with pytest.raises(FhirError):  # `task` still carries the old version
            client.update({**task, "status": "completed"})
        client.update({**client.search("Task", {"_id": task["id"]})[0], "status": "requested"})


def test_resources_pass_server_validation(stored):
    """Everything Nightglass writes, including what a pipeline run adds."""
    with FhirClient(BASE_URL) as client:
        pipeline.run(client, load_site(DEMO.site), as_of_for(DEMO, TZ), READINGS)
        written = [
            resource
            for kind in ("Observation", "RiskAssessment", "Task")
            for resource in client.search(kind, {"_tag": f"{TAG_SYSTEM}|{TAG_CODE}"})
        ]
    problems = []
    with httpx.Client(headers=HEADERS, timeout=60) as http:
        for resource in [*stored, *written]:
            outcome = http.post(
                f"{BASE_URL}/{resource['resourceType']}/$validate", json=resource
            ).json()
            problems += [
                (resource["identifier"][0]["value"], issue.get("diagnostics"))
                for issue in outcome.get("issue", [])
                if issue["severity"] in ("error", "fatal")
            ]
    assert not problems
