"""Command line interface."""

import json
import os
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import typer

from nightglass import history, pipeline
from nightglass.config import ROOT, load_site
from nightglass.fhir.client import FhirClient, FhirError
from nightglass.fhir.loader import load as load_resources
from nightglass.handoff.llm import DEFAULT_MODEL, AnthropicClient, LLMClient, ReplayClient
from nightglass.records import read_readings
from nightglass.synth.generate import as_of_for
from nightglass.synth.generate import generate as generate_data
from nightglass.synth.scenario import load_scenario

app = typer.Typer(add_completion=False, help="Synthetic overnight data to a nurse follow-up task.")

ScenarioName = Annotated[str, typer.Option("--scenario", help="File in config/scenarios.")]
DEFAULT_FHIR = "http://localhost:8080/fhir"
RUNS_DIR = ROOT / "data" / "runs"
REPLAY_DIR = ROOT / "config" / "replay"


class Source(StrEnum):
    template = "template"
    replay = "replay"
    live = "live"


def data_dir(scenario: str) -> Path:
    return ROOT / "data" / "generated" / scenario


def fail(message: str) -> typer.Exit:
    typer.echo(message, err=True)
    return typer.Exit(1)


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=value lines. Variables already set in the shell win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, separator, value = line.partition("=")
        if separator and value.strip() and not name.lstrip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip())


def fhir_url() -> str:
    return os.environ.get("FHIR_BASE_URL", DEFAULT_FHIR)


def live_client() -> AnthropicClient:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise fail("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")
    return AnthropicClient(
        model=os.environ.get("LLM_MODEL", DEFAULT_MODEL),
        timeout=float(os.environ.get("LLM_TIMEOUT_SECONDS", "30")),
        effort=os.environ.get("LLM_EFFORT", "low") or None,
    )


@app.callback()
def main() -> None:
    load_env()


@app.command()
def generate(scenario: ScenarioName):
    """Write synthetic sensor readings and FHIR resources."""
    plan = load_scenario(scenario)
    tz = ZoneInfo(load_site(plan.site).timezone)
    sensor, resources = generate_data(plan, tz, data_dir(plan.name))
    typer.echo(f"wrote {sensor}\nwrote {resources}")
    typer.echo(f"run with --site {plan.site} --as-of {as_of_for(plan, tz).isoformat()}")


@app.command()
def load(scenario: ScenarioName):
    """Load the generated resources into the FHIR server. Safe to repeat."""
    path = data_dir(scenario) / "resources.json"
    if not path.exists():
        raise fail(f"{path} not found: run `nightglass generate --scenario {scenario}`")
    resources = json.loads(path.read_text(encoding="utf-8"))
    try:
        with FhirClient(fhir_url()) as client:
            created, present = load_resources(client, resources)
    except FhirError as error:
        raise fail(str(error)) from error
    typer.echo(f"{created} created, {present} already present on {fhir_url()}")


def write_report(report: dict, directory: Path, as_of: datetime) -> Path:
    """Each run gets its own file; an earlier report is never overwritten."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{report['site']}_{as_of:%Y%m%dT%H%M}"
    number = 1
    while (path := directory / f"{stem}_{number:03}.json").exists():
        number += 1
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return path


def summary(report: dict) -> str:
    header = ("resident", "quality", "checks", "score", "band", "task", "owner", "handoff")
    rows = [header]
    for entry in report["residents"]:
        scored, task, handoff = entry["score"], entry["task"], entry["handoff"]
        source = handoff["source"] if handoff else "-"
        if source == "llm" and report["llm"]["mode"] == "replay":
            source = "replay"
        rows.append(
            (
                entry["key"],
                entry["status"],
                ",".join(c["id"] for c in entry["checks"]) or "-",
                str(scored["points"]) if scored else "-",
                scored["band"] if scored else "-",
                f"{task['action']} {task['priority']}" if task else "-",
                task["owner"] if task else "-",
                source,
            )
        )
    for group in report["unmatched"]:
        task = group["task"]
        rows.append(
            (
                "(unmatched)",
                "-",
                "DQ14",
                "-",
                "-",
                f"{task['action']} {task['priority']}",
                task["owner"],
                "-",
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(len(header))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in rows
    )


@app.command()
def run(
    site: Annotated[str, typer.Option(help="File in config/sites.")],
    as_of: Annotated[str, typer.Option("--as-of", help="ISO 8601 time with offset.")],
    llm: Annotated[Source, typer.Option(help="Who words the handoff.")] = Source.template,
    scenario: ScenarioName = "demo",
    sensor: Annotated[Path | None, typer.Option(help="Sensor CSV to read instead.")] = None,
    out: Annotated[Path, typer.Option(help="Where run reports go.")] = RUNS_DIR,
):
    """Assess every resident, then create or update follow-up tasks. Safe to repeat."""
    try:
        moment = datetime.fromisoformat(as_of)
    except ValueError as error:
        raise typer.BadParameter(f"not an ISO 8601 time: {as_of}") from error
    if moment.utcoffset() is None:
        raise typer.BadParameter("--as-of needs a UTC offset, for example -06:00")
    config = load_site(site)
    path = sensor or data_dir(scenario) / "sensor.csv"
    if not path.exists():
        raise fail(f"{path} not found: run `nightglass generate --scenario {scenario}`")

    client_llm: LLMClient | None = None
    if llm is Source.live:
        client_llm = live_client()
    elif llm is Source.replay:
        client_llm = ReplayClient.from_file(REPLAY_DIR / f"{scenario}.yaml")

    try:
        with FhirClient(fhir_url()) as client:
            report = pipeline.run(client, config, moment, read_readings(path), client_llm)
    except FhirError as error:
        raise fail(f"{error}\nThe run did not finish, so no report was written.") from error

    typer.echo(f"{config.display_name}, night ending {report['night']}. {report['disclaimer']}\n")
    typer.echo(summary(report))
    if report["skipped"]:
        typer.echo(f"\nskipped (discharged, no readings): {', '.join(report['skipped'])}")
    typer.echo(f"\nreport: {write_report(report, out, moment)}")


@app.command("eval")
def evaluate(
    out: Annotated[Path | None, typer.Option(help="Where the report goes.")] = None,
    live: Annotated[bool, typer.Option("--live", help="Call the model. Costs money.")] = False,
    review: Annotated[bool, typer.Option("--review", help="Summarize review.csv.")] = False,
):
    """Run every deterministic case offline and write a report. No API key needed."""
    # Imported here: the harness drives this command line itself.
    from nightglass.evaluation import live as live_eval
    from nightglass.evaluation import report
    from nightglass.evaluation.harness import run_all

    if review:
        typer.echo(live_eval.review_summary(out or report.REPORT_DIR))
        return
    if live:
        model = live_client()
        count = len(live_eval.plan())
        typer.echo(f"{count} runs on {model.model}, at most {2 * count} requests")
        try:
            path = live_eval.run(model, datetime.now(UTC), out or report.REPORT_DIR, typer.echo)
        except RuntimeError as error:
            raise fail(str(error)) from error
        typer.echo(f"report: {path}")
        typer.echo("label the claims in review.csv, then: nightglass eval --review")
        return

    results = run_all()
    path = report.write(results, datetime.now(UTC), out or report.REPORT_DIR)
    for result in results:
        if result.passed is False:
            typer.echo(f"FAIL {result.id} {result.title}: {'; '.join(result.details)}")
    typer.echo(f"first-spec cases: {report.total(results, False)} passed")
    typer.echo(f"added cases:      {report.total(results, True)} passed")
    typer.echo(f"report: {path}")
    if any(result.passed is False for result in results):
        raise typer.Exit(1)


@app.command("history")
def show_history(
    runs: Annotated[Path, typer.Option(help="Folder of run reports.")] = RUNS_DIR,
):
    """Answer the questions in sql/ from the saved run reports."""
    typer.echo(history.answers(runs))


if __name__ == "__main__":
    app()
