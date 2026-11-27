"""Who is told, how urgently, and whether an existing task already covers it.

Pure decisions over plain data; pipeline.py does the reading and writing. The aim is one
open task per resident and problem, which gets louder when things get worse and never
quieter on its own.
"""

import hashlib
from dataclasses import dataclass
from datetime import date

from nightglass.config import Route, Routing
from nightglass.fhir import builders
from nightglass.scoring import Band

# Any of these means somebody still has the task on their list.
OPEN_STATUSES = frozenset(
    {"draft", "requested", "received", "accepted", "ready", "in-progress", "on-hold"}
)
PRIORITIES = ("routine", "urgent", "asap", "stat")
RISK = "risk"
DATA_QUALITY = "data-quality"


@dataclass(frozen=True)
class Plan:
    action: str  # "create", "update" or "unchanged"
    reason: str
    owner: str
    priority: str
    task: dict | None = None  # the existing task, for update and unchanged


def route_for(band: Band, comfort_care: bool, routing: Routing) -> Route | None:
    """The route for a scored resident. Comfort care changes who, never whether."""
    if band is Band.NONE:
        return None
    if comfort_care:
        return routing.comfort_care
    return routing.escalate if band is Band.ESCALATE else routing.watch


def description_for(existing: str, new: str) -> str:
    """An open task that said escalate keeps saying so after a quieter night."""
    escalated = f"({Band.ESCALATE})"
    return existing if escalated in existing and escalated not in new else new


def digest(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def nights_covered(task: dict) -> set[date]:
    return {
        date.fromisoformat(item["valueDate"])
        for item in task.get("input", [])
        if builders.NIGHT_DATE in (c.get("code") for c in item["type"].get("coding", []))
    }


def _rank(priority: str) -> int:
    return PRIORITIES.index(priority)


def _unchanged(task: dict, reason: str) -> Plan:
    owner = task.get("owner", {}).get("display", "")
    return Plan("unchanged", reason, owner, task.get("priority", "routine"), task)


def plan(existing: list[dict], night: date, route: Route, comfort_care: bool = False) -> Plan:
    """`existing` holds every task already stored under this resident-and-problem key."""
    still_open = sorted(
        (t for t in existing if t["status"] in OPEN_STATUSES),
        key=lambda t: (t.get("authoredOn", ""), t.get("id", "")),
    )
    if not still_open:
        for task in existing:
            if night in nights_covered(task):
                return _unchanged(task, "a closed task already covers this night")
        return Plan("create", "no open task", route.owner, route.priority)

    task = still_open[0]
    covered = nights_covered(task)
    if night in covered:
        return _unchanged(task, "this night is already on the open task")
    if covered and night < max(covered):
        return _unchanged(task, "the open task already covers a later night")
    current = task.get("priority", "routine")
    raised = _rank(route.priority) > _rank(current)
    owner = route.owner if raised or comfort_care else task.get("owner", {}).get("display", "")
    priority = route.priority if raised else current
    return Plan("update", "added to the open task", owner, priority, task)
