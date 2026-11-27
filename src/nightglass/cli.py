"""Command line interface."""

import json
import os
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo

import typer

from nightglass.config import ROOT, load_site
from nightglass.fhir.client import FhirClient, FhirError
from nightglass.fhir.loader import load as load_resources
from nightglass.synth.generate import as_of_for
from nightglass.synth.generate import generate as generate_data
from nightglass.synth.scenario import load_scenario

app = typer.Typer(add_completion=False, help="Synthetic overnight data to a nurse follow-up task.")

ScenarioName = Annotated[str, typer.Option("--scenario", help="File in config/scenarios.")]
DEFAULT_FHIR = "http://localhost:8080/fhir"


def data_dir(scenario: str) -> Path:
    return ROOT / "data" / "generated" / scenario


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
        typer.echo(f"{path} not found: run `nightglass generate --scenario {scenario}`", err=True)
        raise typer.Exit(1)
    resources = json.loads(path.read_text(encoding="utf-8"))
    base_url = os.environ.get("FHIR_BASE_URL", DEFAULT_FHIR)
    try:
        with FhirClient(base_url) as client:
            created, present = load_resources(client, resources)
    except FhirError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"{created} created, {present} already present on {base_url}")


if __name__ == "__main__":
    app()
