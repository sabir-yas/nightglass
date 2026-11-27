"""The SQL answers match what the demo runs did."""

import json

from nightglass import history, pipeline
from nightglass.cli import REPLAY_DIR, write_report
from nightglass.config import load_site
from nightglass.fhir.client import FhirClient
from nightglass.fhir.fake import FakeFhir
from nightglass.fhir.loader import load
from nightglass.handoff.llm import ReplayClient
from nightglass.synth.generate import as_of_for, resources_for
from tests.test_demo import DEMO, READINGS, TZ


def test_queries_over_a_run_and_its_rerun(tmp_path):
    server, as_of = FakeFhir(), as_of_for(DEMO, TZ)
    with FhirClient("http://fake/fhir", transport=server.transport()) as client:
        load(client, resources_for(DEMO, TZ))
        for _ in range(2):
            llm = ReplayClient.from_file(REPLAY_DIR / "demo.yaml")
            report = pipeline.run(client, load_site("site_a"), as_of, READINGS, llm)
            write_report(json.loads(json.dumps(report)), tmp_path, as_of)

    database = history.load(tmp_path)

    def rows(name):
        query = (history.QUERY_DIR / name).read_text(encoding="utf-8")
        return database.execute(query).fetchall()

    assert sum(r[-1] for r in rows("1_alert_volume.sql")) == 6  # the rerun adds nothing
    assert [r[1:] for r in rows("2_blocked_by_check.sql")] == [
        ("DQ01", 2, 8, 25.0),
        ("DQ07", 2, 8, 25.0),
    ]
    assert rows("3_fallback_rate.sql") == [("site_a", "replay", 3, 0, 0.0)]
    assert [r[1:] for r in rows("4_rejected_drafts.sql")] == [
        ("V4", 1),
        ("V6", 1),
        ("V7", 1),
        ("V9", 1),
    ]
    printed = history.answers(tmp_path)
    assert "Alert volume" in printed and "sql/4_rejected_drafts.sql" in printed


def test_tasks_for_unmatched_readings_count_as_alerts_not_residents(tmp_path):
    task = {"kind": "data-quality", "action": "create", "priority": "routine", "owner": "IT"}
    report = {"site": "site_a", "night": "2026-04-10", "llm": {"mode": "template"}}
    report |= {"residents": [], "unmatched": [{"task": task}]}
    write_report(report, tmp_path, as_of_for(DEMO, TZ))
    database = history.load(tmp_path)
    query = (history.QUERY_DIR / "1_alert_volume.sql").read_text(encoding="utf-8")
    assert database.execute(query).fetchall()[0][-1] == 1
    assert database.execute("SELECT COUNT(resident) FROM assessment").fetchone() == (0,)


def test_no_reports_gives_empty_answers(tmp_path):
    assert history.answers(tmp_path).count("(no rows)") == 4
