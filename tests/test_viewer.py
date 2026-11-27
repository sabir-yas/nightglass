"""Every resident page of the viewer renders from a real run report."""

import json
from pathlib import Path

import pytest

from nightglass import pipeline
from nightglass.cli import REPLAY_DIR, write_report
from nightglass.config import load_site
from nightglass.fhir.client import FhirClient
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.handoff.llm import ReplayClient
from nightglass.records import Reading
from nightglass.synth.generate import as_of_for, resources_for
from tests.test_demo import DEMO, READINGS, TZ

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
VIEWER = str(Path(__file__).parents[1] / "app" / "viewer.py")


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("runs")
    server, as_of = FakeFhir(), as_of_for(DEMO, TZ)
    stray = Reading("dev-404", "NG-0404", "2026-04-10T01:00:00-06:00", 16.0, 20.0)
    with FhirClient("http://fake/fhir", transport=server.transport()) as client:
        load(client, resources_for(DEMO, TZ))
        for _ in range(2):
            llm = ReplayClient.from_file(REPLAY_DIR / "demo.yaml")
            report = pipeline.run(client, load_site("site_a"), as_of, [*READINGS, stray], llm)
            write_report(json.loads(json.dumps(report)), folder, as_of)
    return folder


def open_viewer(folder, monkeypatch):
    monkeypatch.setenv("NIGHTGLASS_RUNS", str(folder))
    app = AppTest.from_file(VIEWER, default_timeout=60).run()
    assert not app.exception, app.exception
    return app


def texts(app):
    return "\n".join(str(e.value) for kind in (app.text, app.error, app.warning) for e in kind)


def test_every_resident_renders(runs, monkeypatch):
    app = open_viewer(runs, monkeypatch)
    assert "Synthetic data. Demo score, not clinically validated." in texts(app)
    assert "match no patient" in texts(app)
    for option in list(app.sidebar.radio[0].options):
        key = option.split(" ")[0]
        app.sidebar.radio[0].set_value(key).run()
        assert not app.exception, (key, app.exception)


def test_it_opens_on_the_run_with_handoffs_and_shows_the_blocked_draft(runs, monkeypatch):
    app = open_viewer(runs, monkeypatch)
    assert app.sidebar.selectbox[1].value.endswith("_001.json")
    app.sidebar.radio[0].set_value("demo-res-003").run()
    shown = texts(app)
    assert "Rejected, never written to a task" in shown and "Injected test fixture" in shown
    assert [s.value for s in app.subheader].count("Blocked drafts (1)") == 1


def test_an_empty_folder_explains_what_to_do(tmp_path, monkeypatch):
    app = open_viewer(tmp_path, monkeypatch)
    assert "nightglass run" in app.info[0].value
