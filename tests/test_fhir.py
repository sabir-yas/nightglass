from collections import Counter
from zoneinfo import ZoneInfo

import httpx
import pytest

from nightglass.fhir.builders import MRN, SYNTH_ID, TAG_CODE, TAG_SYSTEM, patient
from nightglass.fhir.client import FhirClient, FhirError
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.synth.generate import resources_for
from nightglass.synth.scenario import load_scenario

RESOURCES = resources_for(load_scenario("demo"), ZoneInfo("America/Denver"))
TAGGED = {"_tag": f"{TAG_SYSTEM}|{TAG_CODE}"}


def _client(fake):
    return FhirClient("http://fake/fhir", transport=fake.transport())


def test_loading_twice_creates_no_duplicates():
    fake = FakeFhir()
    with _client(fake) as client:
        assert load(client, RESOURCES) == (len(RESOURCES), 0)
        assert load(client, RESOURCES) == (0, len(RESOURCES))
    assert Counter(r["resourceType"] for r in fake.resources.values()) == Counter(
        r["resourceType"] for r in RESOURCES
    )


def test_references_point_at_server_ids():
    fake = FakeFhir()
    with _client(fake) as client:
        load(client, RESOURCES)
    uses = [r for r in fake.resources.values() if r["resourceType"] == "DeviceUseStatement"]
    assert all(use["subject"]["reference"] in fake.resources for use in uses)
    devices = [r for r in fake.resources.values() if r["resourceType"] == "Device"]
    assert {use["device"]["reference"] for use in uses} == {f"Device/{d['id']}" for d in devices}


def test_patients_sharing_an_mrn_stay_separate():
    one = patient("a", "NG-1", "Ann", "Ash", load_scenario("demo").morning)
    two = patient("b", "NG-1", "Bo", "Bay", load_scenario("demo").morning)
    fake = FakeFhir()
    with _client(fake) as client:
        assert load(client, [one, two]) == (2, 0)
        assert len(client.search("Patient", {"identifier": f"{MRN}|NG-1"})) == 2


def test_search_follows_pages():
    fake = FakeFhir(page_size=3)
    with _client(fake) as client:
        load(client, RESOURCES)
        patients = client.search("Patient", TAGGED)
    assert len(patients) == 8
    assert len({p["id"] for p in patients}) == 8


def test_every_resource_is_tagged_and_identified():
    for resource in RESOURCES:
        assert resource["meta"]["tag"] == [{"system": TAG_SYSTEM, "code": TAG_CODE}]
    keys = [i["value"] for r in RESOURCES for i in r["identifier"] if i["system"] == SYNTH_ID]
    assert len(keys) == len(set(keys)) == len(RESOURCES)


def test_unreachable_server_raises():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    with FhirClient("http://nowhere/fhir", transport=httpx.MockTransport(refuse)) as client:
        with pytest.raises(FhirError, match="cannot reach"):
            client.search("Patient", TAGGED)


def test_server_error_raises():
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
    with FhirClient("http://x/fhir", transport=transport) as client:
        with pytest.raises(FhirError, match="500"):
            load(client, RESOURCES)


def test_dangling_reference_is_refused():
    with _client(FakeFhir()) as client, pytest.raises(ValueError, match="not yet loaded"):
        load(client, [r for r in RESOURCES if r["resourceType"] != "Patient"])
