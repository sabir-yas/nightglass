"""The text a nurse reads on the task. Plain words, written by code around the handoff."""

from datetime import date

from nightglass.handoff.compose import Handoff
from nightglass.quality import Assessment
from nightglass.scoring import DISCLAIMER, Score

NOT_CLINICAL = "Demo pipeline, not clinically validated."


def risk_description(scored: Score) -> str:
    return f"Review overnight readings ({scored.band}). {DISCLAIMER}"


def _written_by(handoff: Handoff) -> str:
    if handoff.source != "llm":
        return "written by code from the facts"
    # Replayed drafts carry a label, so a fixture is never presented as model output.
    label = handoff.attempts[-1].generation.label
    return f"{label or 'language model draft'}, passed automatic checks"


def risk_note(night: date, assessment: Assessment, scored: Score, handoff: Handoff) -> str:
    warnings = [f"- {c.id}: {c.message}" for c in assessment.checks] or ["- none"]
    return "\n".join(
        [
            f"Night ending {night}. {DISCLAIMER}",
            f"Band: {scored.band} (score {scored.points}).",
            "",
            f"Handoff ({_written_by(handoff)}):",
            *(f"- {c.text} [{', '.join(c.fact_ids)}]" for c in handoff.draft.claims),
            "Suggested checks: "
            + (", ".join(c.replace("_", " ") for c in handoff.draft.suggested_checks) or "none"),
            "",
            "Rules fired:",
            *(f"- {r.id}: {r.summary}" for r in scored.rules),
            "Data quality warnings:",
            *warnings,
            "Limitations:",
            *(f"- {line}" for line in handoff.limitations),
        ]
    )


DATA_DESCRIPTION = f"Fix a data problem: last night could not be assessed. {NOT_CLINICAL}"


UNMATCHED_DESCRIPTION = f"Fix a data problem: readings match no patient. {NOT_CLINICAL}"


def data_note(night: date, problems: list[str]) -> str:
    return "\n".join(
        [
            f"Night ending {night}. No score was calculated. {NOT_CLINICAL}",
            "The data did not pass the quality gate:",
            *(f"- {problem}" for problem in problems),
        ]
    )
