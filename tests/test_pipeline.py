"""The whole run against the in-memory server: what gets written, and what never does."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from nightglass import cli, pipeline
from nightglass.config import load_site
from nightglass.fhir.client import FhirClient, FhirError
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.handoff.llm import Generation, LLMError, ReplayClient
from nightglass.records import write_readings
from nightglass.synth.generate import as_of_for, resources_for
from tests.test_demo import DEMO, READINGS, TZ

SITE = load_site("site_a")
AS_OF = as_of_for(DEMO, TZ)
BAD_TEXT = "Likely sepsis; start antibiotics."


@pytest.fixture
def server():
    fake = FakeFhir()
    with FhirClient("http://fake/fhir", transport=fake.transport()) as client:
        load(client, resources_for(DEMO, TZ))
    return fake


def execute(server, llm=None):
    with FhirClient("http://fake/fhir", transport=server.transport()) as client:
        return pipeline.run(client, SITE, AS_OF, READINGS, llm)


def stored(server, resource_type):
    return [r for ref, r in server.resources.items() if ref.startswith(f"{resource_type}/")]


def by_key(report):
    return {entry["key"].removeprefix("demo-"): entry for entry in report["residents"]}


def test_demo_run_tells_the_story(server):
    entries = by_key(execute(server))
    tasks = {
        key: (e["task"]["kind"], e["task"]["priority"], e["task"]["owner"])
        for key, e in entries.items()
        if e["task"]
    }
    assert tasks == {
        "res-003": ("risk", "urgent", "Charge Nurse"),
        "res-004": ("risk", "routine", "Unit Nurse"),
        "res-005": ("data-quality", "routine", "Facility IT"),
        "res-006": ("data-quality", "routine", "Facility IT"),
        "res-007": ("data-quality", "routine", "Facility IT"),
        "res-008": ("risk", "routine", "Hospice Liaison"),
    }
    assert len(stored(server, "RiskAssessment")) == 5  # every scored resident, no blocked one


def test_the_report_is_plain_json(server):
    """No object may slip into the report as its Python string form."""
    report = execute(server, ReplayClient.from_file(cli.REPLAY_DIR / "demo.yaml"))
    loaded = json.loads(json.dumps(report))
    handoff = by_key(loaded)["res-003"]["handoff"]
    assert handoff["draft"]["claims"][0]["fact_ids"][0] == "F_RR_NIGHT"
    assert handoff["attempts"][0]["failures"][0]["id"] == "V4"


def test_every_task_says_it_is_not_clinically_validated(server):
    execute(server)
    for task in stored(server, "Task"):
        assert "not clinically validated" in task["description"]
        assert "not clinically validated" in task["note"][0]["text"]
        assert "2026-04-10" in task["note"][0]["text"]


def test_blocked_residents_get_plain_language_and_no_score(server):
    entry = by_key(execute(server))["res-005"]
    assert entry["score"] is None and entry["handoff"] is None and entry["facts"] == []
    assert "of the night has usable breathing data" in entry["task"]["notes"][0]


def test_claims_trace_back_to_stored_resources(server):
    entry = by_key(execute(server))["res-003"]
    facts = {f["id"]: f for f in entry["facts"]}
    for fact in facts.values():
        assert fact["source"] in server.resources, fact["id"]
    night = server.resources[facts["F_RR_NIGHT"]["source"]]
    assert night["valueQuantity"]["value"] == facts["F_RR_NIGHT"]["value"] == 25.0
    usual = server.resources[facts["F_RR_BASELINE"]["source"]]
    parts = [
        server.resources[p["reference"]]["valueQuantity"]["value"] for p in usual["derivedFrom"]
    ]
    assert len(parts) == 7 and sorted(parts)[3] == usual["valueQuantity"]["value"]


def test_a_second_run_writes_nothing(server):
    execute(server)
    before = json.dumps(server.resources, sort_keys=True)
    second = execute(server)
    assert json.dumps(server.resources, sort_keys=True) == before
    assert {e["task"]["action"] for e in second["residents"] if e["task"]} == {"unchanged"}
    assert all(e["handoff"] is None for e in second["residents"])


class Rejected:
    mode, model = "test", None

    def generate(self, bundle, failures=()):
        draft = {"claims": [{"text": BAD_TEXT, "fact_ids": []}], "suggested_checks": []}
        return Generation(json.dumps(draft))


class TimingOut:
    mode, model = "test", None

    def generate(self, bundle, failures=()):
        raise LLMError("APITimeoutError: timed out")


@pytest.mark.parametrize("llm,attempts", [(Rejected(), 2), (TimingOut(), 1)])
def test_a_failing_model_never_reaches_a_task(server, llm, attempts):
    entry = by_key(execute(server, llm))["res-003"]
    assert entry["handoff"]["source"] == "template"
    assert len(entry["handoff"]["attempts"]) == attempts
    written = json.dumps(stored(server, "Task"))
    assert "sepsis" not in written and "written by code" in written


def test_replay_blocks_the_injected_draft_and_labels_fixtures(server):
    entry = by_key(execute(server, ReplayClient.from_file(cli.REPLAY_DIR / "demo.yaml")))
    first, second = entry["res-003"]["handoff"]["attempts"]
    assert first["generation"]["label"].startswith("Injected test fixture")
    assert {f["id"] for f in first["failures"]} == {"V4", "V6", "V7", "V9"}
    assert second["failures"] == ()
    for key in ("res-003", "res-004", "res-008"):
        assert entry[key]["handoff"]["source"] == "llm"
        note = entry[key]["task"]["notes"][0]
        assert "hand-written" in note and "language model draft" not in note
    assert "pneumonia" not in json.dumps(stored(server, "Task"))


def test_a_failed_write_stops_the_run(server):
    real = server.transport()

    def broken(request):
        if request.method == "POST" and request.url.path.endswith("/Task"):
            return httpx.Response(500, text="disk full")
        return real.handler(request)

    with FhirClient("http://fake/fhir", transport=httpx.MockTransport(broken)) as client:
        with pytest.raises(FhirError, match="disk full"):
            pipeline.run(client, SITE, AS_OF, READINGS)


def test_a_task_changed_by_someone_else_is_not_overwritten(server):
    execute(server)
    task = stored(server, "Task")[0]
    stale = json.loads(json.dumps(task))
    with FhirClient("http://fake/fhir", transport=server.transport()) as client:
        client.update({**task, "status": "accepted"})
        with pytest.raises(FhirError, match="409"):
            client.update({**stale, "status": "completed"})


def test_cli_run_writes_a_new_report_each_time(server, tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "FhirClient", lambda url: FhirClient(url, transport=server.transport())
    )
    sensor = tmp_path / "sensor.csv"
    write_readings(sensor, READINGS)
    arguments = ["run", "--site", "site_a", "--as-of", AS_OF.isoformat()]
    arguments += ["--sensor", str(sensor), "--out", str(tmp_path / "runs")]
    for _ in range(2):
        outcome = CliRunner().invoke(cli.app, arguments)
        assert outcome.exit_code == 0, outcome.output
    assert "Hospice Liaison" in outcome.output
    reports = sorted((tmp_path / "runs").glob("*.json"))
    assert len(reports) == 2
    text = reports[0].read_text(encoding="utf-8")
    assert "NG-0001" not in text and "Alder" not in text  # synthetic ids only


@pytest.mark.parametrize(
    "as_of,message", [("yesterday", "not an ISO 8601"), ("2026-04-10T06:30:00", "UTC offset")]
)
def test_cli_rejects_a_vague_time(as_of, message):
    outcome = CliRunner().invoke(cli.app, ["run", "--site", "site_a", "--as-of", as_of])
    assert outcome.exit_code == 2 and message in outcome.output


def test_live_mode_needs_a_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(cli, "load_env", lambda: None)
    sensor = tmp_path / "sensor.csv"
    write_readings(sensor, [])
    arguments = ["run", "--site", "site_a", "--as-of", AS_OF.isoformat(), "--llm", "live"]
    outcome = CliRunner().invoke(cli.app, [*arguments, "--sensor", str(sensor)])
    assert outcome.exit_code == 1 and "ANTHROPIC_API_KEY is not set" in outcome.output


def test_env_file_does_not_override_the_shell(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# note\nNG_A=file\nNG_B=file\nNG_C=\n", encoding="utf-8")
    monkeypatch.setenv("NG_A", "shell")
    monkeypatch.delenv("NG_B", raising=False)
    monkeypatch.delenv("NG_C", raising=False)
    cli.load_env(env)
    import os

    assert (os.environ["NG_A"], os.environ["NG_B"], os.environ.get("NG_C")) == (
        "shell",
        "file",
        None,
    )
    monkeypatch.delenv("NG_B")
