"""One run: one site, one `as_of`, every resident, from FHIR and sensor rows to tasks.

Safe to repeat. Any failed read or write raises, and then there is no run report.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from nightglass import nights, notes, routing
from nightglass.config import Route, SiteConfig
from nightglass.facts import Fact, build_facts
from nightglass.fhir import builders
from nightglass.fhir.client import FhirClient
from nightglass.fhir.reader import read_roster
from nightglass.handoff.compose import compose
from nightglass.handoff.llm import Bundle, LLMClient
from nightglass.nights import round1
from nightglass.quality import Assessment, Night, Status, assess
from nightglass.records import Reading
from nightglass.scoring import DISCLAIMER, Score, score


class _Run:
    def __init__(self, client: FhirClient, site: SiteConfig, as_of: datetime, night: date):
        self.client, self.site, self.as_of, self.night = client, site, as_of, night
        self.tz = ZoneInfo(site.timezone)

    def store(self, resource: dict) -> str:
        key = resource["identifier"][0]["value"]
        return self.client.create_if_absent(resource, builders.SYNTH_ID, key)[0]

    # --- evidence ----------------------------------------------------------------

    def nightly(self, assessment: Assessment, night: Night, kind: str) -> str:
        value = round1(getattr(night, kind))
        # The value is part of the key: corrected data gets a new Observation, and an
        # old claim never ends up pointing at a different number.
        key = f"{assessment.resident.key}-nightly-{night.morning}-{kind}-{value}"
        window = nights.window(night.morning, self.tz)
        start, end = (t.astimezone(self.tz) for t in window)
        subject = assessment.resident.ref
        return self.store(builders.nightly(key, subject, kind, value, start, end))

    def baseline(self, assessment: Assessment, kind: str) -> str:
        """The usual value, derived from the nightly Observations behind it."""
        mornings = assessment.baseline.mornings
        used = [n for n in assessment.history if n.morning in mornings]
        parts = tuple(
            self.nightly(assessment, n, kind) for n in used if getattr(n, kind) is not None
        )
        value = round1(getattr(assessment.baseline, kind))
        key = f"{assessment.resident.key}-baseline-{self.night}-{kind}-{value}"
        start = nights.window(min(mornings), self.tz)[0].astimezone(self.tz)
        end = nights.window(max(mornings), self.tz)[1].astimezone(self.tz)
        resource = builders.nightly(
            key, assessment.resident.ref, kind, value, start, end, derived_from=parts
        )
        resource["method"] = {"text": "Median of usable earlier nights"}
        return self.store(resource)

    def sources(self, assessment: Assessment) -> dict[str, str]:
        """Write the derived Observations and say which one each nightly fact rests on."""
        found: dict[str, str] = {}
        for kind, prefix in (("rr", "RR"), ("motion", "MOTION")):
            if getattr(assessment.tonight, kind) is None:
                continue
            tonight = self.nightly(assessment, assessment.tonight, kind)
            found[f"F_{prefix}_NIGHT"] = found[f"F_{prefix}_DELTA"] = tonight
            if assessment.baseline and getattr(assessment.baseline, kind) is not None:
                found[f"F_{prefix}_BASELINE"] = self.baseline(assessment, kind)
        if assessment.previous and assessment.previous.rr is not None and assessment.baseline:
            found["F_RR_PREVIOUS"] = self.nightly(assessment, assessment.previous, "rr")
        return found

    def record_score(self, assessment: Assessment, scored: Score, facts: tuple[Fact, ...]) -> str:
        rules = tuple(r.id for r in scored.rules)
        key = (
            f"{assessment.resident.key}-risk-{self.site.site_id}-{self.night}-"
            f"{scored.points}-{'.'.join(rules) or 'none'}"
        )
        basis = tuple(dict.fromkeys(f.source for f in facts if f.source))
        return self.store(
            builders.risk_assessment(
                key,
                assessment.resident.ref,
                self.as_of,
                scored.band,
                scored.points,
                rules,
                basis,
                DISCLAIMER,
            )
        )

    # --- tasks -------------------------------------------------------------------

    def task(
        self,
        kind: str,
        key_parts: tuple[str, ...],
        route: Route,
        description: str,
        write_note: Callable[[], str],
        subject: str | None = None,
        focus: str | None = None,
        comfort_care: bool = False,
    ) -> dict:
        """Create or update the one open task for this key. `write_note` runs only if needed."""
        task_key = routing.digest(self.site.site_id, *key_parts)
        existing = self.client.search("Task", {"identifier": f"{builders.TASK_KEY}|{task_key}"})
        plan = routing.plan(existing, self.night, route, comfort_care)
        task, action, reason = plan.task, plan.action, plan.reason
        if action == "create":
            task_id = routing.digest(self.site.site_id, *key_parts, str(self.night))
            resource = builders.task(
                task_id,
                task_key,
                kind,
                subject,
                focus,
                plan.owner,
                plan.priority,
                description,
                write_note(),
                self.night,
                self.as_of,
            )
            ref, created = self.client.create_if_absent(resource, builders.TASK_ID, task_id)
            if not created:  # another run got there between the search and the create
                action, reason = "unchanged", "another run created this task first"
            task = {**resource, "id": ref.split("/")[1]}
        elif action == "update":
            changed = {
                **task,
                "priority": plan.priority,
                "owner": {"display": plan.owner},
                "description": routing.description_for(task.get("description", ""), description),
                "lastModified": self.as_of.isoformat(),
                "note": [
                    *task.get("note", []),
                    {"time": self.as_of.isoformat(), "text": write_note()},
                ],
                "input": [*task.get("input", []), builders.night_input(self.night)],
            }
            if focus:
                changed["focus"] = {"reference": focus}
            task = self.client.update(changed)
        return {
            "kind": kind,
            "action": action,
            "reason": reason,
            "ref": f"Task/{task['id']}",
            "status": task["status"],
            "priority": task.get("priority"),
            "owner": task.get("owner", {}).get("display"),
            "description": task.get("description"),
            "nights": sorted(str(n) for n in routing.nights_covered(task)),
            "notes": [n["text"] for n in task.get("note", [])],
        }


def _night_summary(night: Night) -> dict:
    return {
        "morning": str(night.morning),
        "rr": night.rr,
        "motion": None if night.motion is None else round1(night.motion),
        "coverage": night.coverage,
        "rows_used": night.rows_used,
        "usable_for_baseline": night.usable_for_baseline,
    }


def _resident(
    run_: _Run, assessment: Assessment, shared_mrns: set[str], llm: LLMClient | None
) -> dict:
    resident, baseline = assessment.resident, assessment.baseline
    entry = {
        "key": resident.key,
        "patient": resident.ref,
        "comfort_care": resident.comfort_care,
        "status": str(assessment.status),
        "checks": [asdict(c) for c in assessment.checks],
        "night": _night_summary(assessment.tonight),
        "history": [_night_summary(n) for n in assessment.history],
        "baseline": None
        if baseline is None
        else {
            "rr": baseline.rr,
            "motion": None if baseline.motion is None else round1(baseline.motion),
            "mornings": [str(m) for m in baseline.mornings],
        },
        "vitals": {kind: v.value for kind, v in assessment.vitals.items()},
        "score": None,
        "facts": [],
        "risk_assessment": None,
        "handoff": None,
        "task": None,
    }
    site = run_.site
    if assessment.status is Status.BLOCKED:
        # A shared record number cannot tell two residents apart, so key on the patient.
        identity = resident.ref if resident.mrn in shared_mrns else resident.mrn
        problems = [f"{c.id}: {c.message}" for c in assessment.checks]
        entry["task"] = run_.task(
            routing.DATA_QUALITY,
            (identity, routing.DATA_QUALITY),
            site.routing.data_quality,
            notes.DATA_DESCRIPTION,
            lambda: notes.data_note(run_.night, problems),
            subject=resident.ref,
        )
        return entry

    scored = score(assessment, site.thresholds)
    sources = run_.sources(assessment)
    facts = tuple(replace(f, source=sources.get(f.id, f.source)) for f in build_facts(assessment))
    risk = run_.record_score(assessment, scored, facts)
    entry |= {
        "score": {
            "points": scored.points,
            "band": str(scored.band),
            "rules": [asdict(r) for r in scored.rules],
        },
        "facts": [asdict(f) for f in facts],
        "risk_assessment": risk,
    }
    route = routing.route_for(scored.band, resident.comfort_care, site.routing)
    if route is None:
        return entry

    def write_note() -> str:
        # Only now, when something will be written, is a handoff worth generating.
        handoff = compose(Bundle(resident.key, facts), llm)
        entry["handoff"] = asdict(handoff) | {"draft": handoff.draft.model_dump(mode="json")}
        return notes.risk_note(run_.night, assessment, scored, handoff)

    entry["task"] = run_.task(
        routing.RISK,
        (resident.mrn, routing.RISK),
        route,
        notes.risk_description(scored),
        write_note,
        subject=resident.ref,
        focus=risk,
        comfort_care=resident.comfort_care,
    )
    return entry


def run(
    client: FhirClient,
    site: SiteConfig,
    as_of: datetime,
    readings: list[Reading],
    llm: LLMClient | None = None,
) -> dict:
    """Process every resident and return the run report. Without `llm`, uses the template."""
    roster = read_roster(client)
    gate = assess(roster, readings, as_of, ZoneInfo(site.timezone))
    run_ = _Run(client, site, as_of, gate.morning)
    counts = Counter(r.mrn for r in roster.residents)
    shared = {mrn for mrn, count in counts.items() if count > 1}
    residents = [_resident(run_, a, shared, llm) for a in gate.assessments]

    unmatched = []
    for group in gate.unmatched:
        problem = (
            f"DQ14: {group.message} Check the record number set for "
            f"device {', '.join(group.devices) or 'unknown'}."
        )
        task = run_.task(
            routing.DATA_QUALITY,
            (group.mrn, "unmatched-readings"),
            site.routing.data_quality,
            notes.UNMATCHED_DESCRIPTION,
            lambda problem=problem: notes.data_note(gate.morning, [problem]),
        )
        # The report is a log-like file, so it never carries the record number.
        unmatched.append({"devices": list(group.devices), "rows": group.rows, "task": task})

    return {
        "site": site.site_id,
        "site_name": site.display_name,
        "as_of": as_of.isoformat(),
        "night": str(gate.morning),
        "llm": {"mode": llm.mode if llm else "template", "model": llm.model if llm else None},
        "disclaimer": DISCLAIMER,
        "residents": residents,
        "skipped": [r.key for r in gate.skipped],
        "unmatched": unmatched,
    }
