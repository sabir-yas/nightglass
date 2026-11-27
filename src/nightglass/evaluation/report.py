"""Write the deterministic results to evals/reports, exactly as the run produced them."""

import json
import platform
import subprocess
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from nightglass.config import ROOT
from nightglass.evaluation.harness import Result

REPORT_DIR = ROOT / "evals" / "reports"
CAVEAT = (
    "These cases check that the code follows the written rules. The rules and the cases "
    "come from the same project, so passing says nothing about clinical accuracy."
)


def commit() -> str:
    """The commit that was run, marked if tracked or new source files differ from it."""

    def git(*args: str) -> str:
        done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    try:
        head = git("rev-parse", "--short", "HEAD")
        changed = git("status", "--porcelain", "--", ".", ":(exclude)evals/reports")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return f"{head} (with uncommitted changes)" if changed else head


def tally(results: list[Result]) -> dict[str, dict[str, tuple[int, int]]]:
    """{group: {"original" | "added": (passed, counted)}}. Recorded cases are left out."""
    table: dict[str, dict[str, tuple[int, int]]] = {}
    for result in results:
        if result.passed is None:
            continue
        group = table.setdefault(result.group, {"original": (0, 0), "added": (0, 0)})
        kind = "added" if result.added else "original"
        passed, counted = group[kind]
        group[kind] = passed + result.passed, counted + 1
    return table


def total(results: list[Result], added: bool) -> str:
    chosen = [r for r in results if r.passed is not None and r.added is added]
    return f"{sum(r.passed for r in chosen)}/{len(chosen)}"


def markdown(results: list[Result], meta: dict) -> str:
    lines = [
        "# Deterministic evaluation",
        "",
        f"- Run: {meta['run_at']}",
        f"- Commit: {meta['commit']}",
        f"- Python: {meta['python']}",
        "- Model: none (offline, no API key)",
        "",
        CAVEAT,
        "",
        f"**Cases from the first spec: {total(results, False)} passed.** "
        f"Cases added to cover its gaps: {total(results, True)} passed.",
        "",
        "| Group | First spec | Added |",
        "|---|---|---|",
    ]
    for group, counts in tally(results).items():
        cells = [f"{p}/{n}" if n else "-" for p, n in (counts["original"], counts["added"])]
        lines.append(f"| {group} | {cells[0]} | {cells[1]} |")
    failed = [r for r in results if r.passed is False]
    lines += ["", "## Failures", ""]
    lines += [f"- **{r.id}** {r.title}: {'; '.join(r.details)}" for r in failed] or ["None."]
    lines += ["", "## Recorded, not counted", ""]
    lines += [
        f"- **{r.id}** {r.title}: {'; '.join(r.details)}" for r in results if r.passed is None
    ]
    lines += ["", "## Every case", "", "| ID | Case | Origin | Result |", "|---|---|---|---|"]
    names = {True: "pass", False: "FAIL", None: "recorded"}
    lines += [
        f"| {r.id} | {r.title} | {'added' if r.added else 'first spec'} | {names[r.passed]} |"
        for r in results
    ]
    return "\n".join(lines) + "\n"


def write(results: list[Result], now: datetime, directory: Path = REPORT_DIR) -> Path:
    meta = {
        "run_at": now.isoformat(timespec="seconds"),
        "commit": commit(),
        "python": platform.python_version(),
    }
    directory.mkdir(parents=True, exist_ok=True)
    stem = directory / f"{now:%Y%m%dT%H%M%SZ}-deterministic"
    payload = {**meta, "results": [asdict(r) for r in results]}
    stem.with_suffix(".json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    path = stem.with_suffix(".md")
    path.write_text(markdown(results, meta), encoding="utf-8", newline="\n")
    return path
