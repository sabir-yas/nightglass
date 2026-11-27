"""Dedupe, priority and ownership rules."""

from datetime import date

import pytest

from nightglass import routing
from nightglass.config import load_site
from nightglass.fhir import builders
from nightglass.scoring import Band

ROUTES = load_site("site_a").routing
NIGHT = date(2026, 4, 10)
EARLIER = date(2026, 4, 9)


def task(status="requested", nights=(EARLIER,), priority="routine", owner="Unit Nurse", **more):
    return {
        "id": "1",
        "status": status,
        "priority": priority,
        "owner": {"display": owner},
        "input": [builders.night_input(n) for n in nights],
        **more,
    }


@pytest.mark.parametrize(
    "band,comfort,owner",
    [
        (Band.WATCH, False, "Unit Nurse"),
        (Band.ESCALATE, False, "Charge Nurse"),
        (Band.WATCH, True, "Hospice Liaison"),
        (Band.ESCALATE, True, "Hospice Liaison"),
    ],
)
def test_route_for(band, comfort, owner):
    assert routing.route_for(band, comfort, ROUTES).owner == owner


@pytest.mark.parametrize("comfort", [True, False])
def test_band_none_has_no_route(comfort):
    assert routing.route_for(Band.NONE, comfort, ROUTES) is None


@pytest.mark.parametrize("status", sorted(routing.OPEN_STATUSES))
def test_any_unfinished_task_is_updated_rather_than_duplicated(status):
    assert routing.plan([task(status)], NIGHT, ROUTES.watch).action == "update"


@pytest.mark.parametrize(
    "status", ["completed", "cancelled", "rejected", "failed", "entered-in-error"]
)
def test_finished_tasks(status):
    same_night = routing.plan([task(status, nights=(NIGHT,))], NIGHT, ROUTES.watch)
    later_night = routing.plan([task(status)], NIGHT, ROUTES.watch)
    assert (same_night.action, later_night.action) == ("unchanged", "create")


def test_a_higher_priority_brings_its_owner():
    plan = routing.plan([task()], NIGHT, ROUTES.escalate)
    assert (plan.priority, plan.owner) == ("urgent", "Charge Nurse")


def test_a_lower_priority_changes_neither():
    existing = task(priority="urgent", owner="Charge Nurse")
    plan = routing.plan([existing], NIGHT, ROUTES.watch)
    assert (plan.priority, plan.owner) == ("urgent", "Charge Nurse")


def test_comfort_care_owner_wins_without_lowering_priority():
    existing = task(priority="urgent", owner="Charge Nurse")
    plan = routing.plan([existing], NIGHT, ROUTES.comfort_care, comfort_care=True)
    assert (plan.priority, plan.owner) == ("urgent", "Hospice Liaison")


def test_an_older_night_does_not_rewrite_a_newer_task():
    plan = routing.plan([task(nights=(NIGHT,))], EARLIER, ROUTES.escalate)
    assert (plan.action, plan.priority) == ("unchanged", "routine")


def test_the_oldest_open_task_is_chosen():
    old = task(authoredOn="2026-04-01T00:00:00Z", id="9")
    new = task(authoredOn="2026-04-08T00:00:00Z", id="2")
    assert routing.plan([new, old], NIGHT, ROUTES.watch).task["id"] == "9"


def test_keys_do_not_collide_across_boundaries():
    assert routing.digest("site_a", "NG-1", "risk") != routing.digest("site_a", "NG-1", "data")
