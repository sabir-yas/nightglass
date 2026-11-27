"""Read-only viewer for run reports: `streamlit run app/viewer.py`.

Everything shown comes from a report written by `nightglass run`. Text that originates in
the chart or in a model draft is shown as plain text, never as markdown.
"""

import json
import math
import os
from datetime import date
from pathlib import Path

import altair as alt
import streamlit as st

from nightglass.config import ROOT

RUNS_DIR = Path(os.environ.get("NIGHTGLASS_RUNS", ROOT / "data" / "runs"))
BLUE, GREY = "#2a78d6", "#8a8a86"
ORDER = {"escalate": 0, "watch": 1, "BLOCKED": 2, "none": 3}


def reports() -> dict[str, dict]:
    """File name -> report, newest first."""
    paths = sorted(RUNS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    return {p.name: json.loads(p.read_text(encoding="utf-8")) for p in paths}


def outcome(entry: dict) -> str:
    return entry["score"]["band"] if entry["score"] else entry["status"]


def overview(report: dict, residents: list[dict]) -> None:
    rows = []
    for entry in residents:
        task = entry["task"]
        rows.append(
            {
                "Resident": entry["key"],
                "Data quality": entry["status"],
                "Checks": ", ".join(c["id"] for c in entry["checks"]),
                "Score": str(entry["score"]["points"]) if entry["score"] else "-",
                "Band": entry["score"]["band"] if entry["score"] else "not scored",
                "Task": f"{task['priority']}, {task['owner']}" if task else "none",
                "This run": task["action"] if task else "",
            }
        )
    st.dataframe(rows, hide_index=True, width="stretch")
    for group in report["unmatched"]:
        st.error(
            f"DQ14: {group['rows']} readings from {', '.join(group['devices'])} match no "
            f"patient. Task for {group['task']['owner']}."
        )
    if report["skipped"]:
        st.caption(f"Discharged with no readings, skipped: {', '.join(report['skipped'])}")


def trend(entry: dict) -> None:
    nights = [*reversed(entry["history"][:7]), entry["night"]]
    tonight = entry["night"]["morning"]
    data = [
        {
            "Night ending": f"{date.fromisoformat(n['morning']):%b %d}",
            "Breathing rate": n["rr"],
            "Coverage": f"{n['coverage']:.0%}",
            "Counted": "Last night"
            if n["morning"] == tonight
            else ("In baseline" if n["usable_for_baseline"] else "Left out of baseline"),
        }
        for n in nights
        if n["rr"] is not None
    ]
    if not data:
        st.info("No usable breathing readings to plot.")
        return
    values = [d["Breathing rate"] for d in data]
    if entry["baseline"]:
        values.append(entry["baseline"]["rr"])
    # A fixed margin keeps a flat week from being stretched into noise.
    domain = [math.floor(min(values)) - 3, math.ceil(max(values)) + 3]
    base = alt.Chart(alt.Data(values=data)).encode(
        x=alt.X("Night ending:O", sort=None, axis=alt.Axis(labelAngle=0, title="Night ending")),
        y=alt.Y(
            "Breathing rate:Q",
            scale=alt.Scale(domain=domain),
            axis=alt.Axis(format=".0f", title="per minute"),
        ),
    )
    tooltip = ["Night ending:O", "Breathing rate:Q", "Coverage:N", "Counted:N"]
    layers = [
        base.mark_line(color=BLUE, strokeWidth=2),
        base.mark_point(size=90, filled=True, opacity=1, color=BLUE).encode(
            fill=alt.condition(
                alt.datum.Counted == "Left out of baseline", alt.value("white"), alt.value(BLUE)
            ),
            size=alt.condition(alt.datum.Counted == "Last night", alt.value(220), alt.value(80)),
            tooltip=tooltip,
        ),
        base.transform_filter(alt.datum.Counted == "Last night")
        .mark_text(dy=-16, fontWeight="bold", color=GREY)
        .encode(text=alt.Text("Breathing rate:Q", format=".1f")),
    ]
    if entry["baseline"]:
        usual = alt.Chart(alt.Data(values=[{"usual": entry["baseline"]["rr"]}]))
        layers.insert(
            0,
            usual.mark_rule(strokeDash=[6, 4], color=GREY, strokeWidth=2).encode(
                y=alt.Y("usual:Q", scale=alt.Scale(domain=domain))
            ),
        )
    st.altair_chart(alt.layer(*layers).properties(height=260), width="stretch")
    if entry["night"]["rr"] is None:
        st.caption("No usable readings last night, so it is not on the chart.")
    usual = entry["baseline"]["rr"] if entry["baseline"] else None
    st.caption(
        "Overnight median breathing rate. "
        + (f"Dashed line: usual, {usual}/min. " if usual is not None else "No usual value yet. ")
        + "Hollow points are left out of the usual value."
    )
    with st.expander("Table of nights"):
        st.dataframe(data, hide_index=True, width="stretch")


def claims(entry: dict) -> None:
    handoff = entry["handoff"]
    facts = {f["id"]: f for f in entry["facts"]}
    label = handoff["attempts"][-1]["generation"] if handoff["source"] == "llm" else None
    if handoff["source"] == "template":
        st.caption("Written by code from the facts.")
    else:
        st.caption(f"{label['label'] or label['model']}: passed every automatic check.")
    if handoff["fallback_reason"]:
        st.warning("The code-written handoff was used.")
        st.text(handoff["fallback_reason"])
    for claim in handoff["draft"]["claims"]:
        with st.container(border=True):
            st.text(claim["text"])
            with st.expander(f"Evidence: {', '.join(claim['fact_ids'])}"):
                st.dataframe(
                    [
                        {
                            "Fact": i,
                            "Meaning": facts[i]["label"],
                            "Value": "" if facts[i]["value"] is None else str(facts[i]["value"]),
                            "Unit": facts[i]["unit"] or "",
                            "Direction": facts[i]["direction"] or "",
                            "FHIR source": facts[i]["source"] or "",
                        }
                        for i in claim["fact_ids"]
                    ],
                    hide_index=True,
                    width="stretch",
                )
    checks = handoff["draft"]["suggested_checks"]
    st.text("Suggested checks: " + (", ".join(c.replace("_", " ") for c in checks) or "none"))
    st.text("\n".join(f"- {line}" for line in handoff["limitations"]))


def rejected_drafts(handoff: dict) -> None:
    rejected = [a for a in handoff["attempts"] if a["failures"] or a["error"]]
    if not rejected:
        return
    st.subheader(f"Blocked drafts ({len(rejected)})")
    for attempt in rejected:
        with st.container(border=True):
            if attempt["error"]:
                st.error("No draft came back.")
                st.text(attempt["error"])
                continue
            generation = attempt["generation"]
            st.error(
                f"Rejected, never written to a task. Source: "
                f"{generation['label'] or generation['model']}"
            )
            st.code(generation["text"], language="json", wrap_lines=True)
            st.dataframe(
                [{"Check": f["id"], "Why": f["message"]} for f in attempt["failures"]],
                hide_index=True,
                width="stretch",
            )


def detail(entry: dict) -> None:
    st.header(entry["key"])
    columns = st.columns(4)
    columns[0].metric("Data quality", entry["status"])
    columns[1].metric("Score", entry["score"]["points"] if entry["score"] else "not scored")
    columns[2].metric("Band", entry["score"]["band"] if entry["score"] else "-")
    columns[3].metric("Coverage", f"{entry['night']['coverage']:.0%}")
    if entry["comfort_care"]:
        st.info("Comfort care: routed to a different owner, never suppressed.")

    st.subheader("Breathing rate")
    trend(entry)

    st.subheader("Data quality checks")
    if entry["checks"]:
        st.dataframe(
            [
                {"Check": c["id"], "Effect": c["effect"], "Why": c["message"]}
                for c in entry["checks"]
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.write("All checks passed.")

    if entry["score"]:
        st.subheader("Rules fired (demo score, not clinically validated)")
        rules = entry["score"]["rules"]
        if rules:
            st.dataframe(
                [{"Rule": r["id"], "Points": r["points"], "Why": r["summary"]} for r in rules],
                hide_index=True,
                width="stretch",
            )
        else:
            st.write("None.")
    else:
        st.error("Blocked: no score, no risk assessment and no language model call.")

    if entry["handoff"]:
        st.subheader("Handoff")
        claims(entry)
        rejected_drafts(entry["handoff"])

    st.subheader("Task")
    task = entry["task"]
    if not task:
        st.write("No task needed.")
        return
    st.write(
        f"**{task['ref']}** ({task['kind']}), {task['priority']} priority, owner "
        f"**{task['owner']}**, status {task['status']}. This run: {task['action']}, "
        f"{task['reason']}."
    )
    st.text(task["description"])
    for number, note in enumerate(reversed(task["notes"])):
        with st.expander("Latest note" if number == 0 else "Earlier note", expanded=number == 0):
            st.text(note)


def main() -> None:
    st.set_page_config(page_title="Nightglass", layout="wide")
    st.title("Nightglass")
    st.warning("Synthetic data. Demo score, not clinically validated.")
    found = reports()
    if not found:
        st.info(f"No run reports in {RUNS_DIR}. Run `nightglass run` first (see the README).")
        return

    sites = {r["site"]: r["site_name"] for r in found.values()}
    site = st.sidebar.selectbox("Site", sorted(sites), format_func=sites.get)
    runs = [name for name, report in found.items() if report["site"] == site]

    def describe(name: str) -> str:
        report = found[name]
        written = sum(
            bool(r["task"]) and r["task"]["action"] != "unchanged" for r in report["residents"]
        )
        number = name.rsplit("_", 1)[-1].removesuffix(".json")
        mode = report["llm"]["mode"]
        suffix = f"{written} written" if written else "rerun"
        return f"#{number} {mode}, {suffix}"

    # Open on the newest run that did something; a rerun changes nothing.
    useful = [i for i, n in enumerate(runs) if any(r["handoff"] for r in found[n]["residents"])]
    name = st.sidebar.selectbox("Run", runs, index=useful[0] if useful else 0, format_func=describe)
    report = found[name]
    residents = sorted(report["residents"], key=lambda e: (ORDER[outcome(e)], e["key"]))

    st.caption(f"{report['site_name']}, night ending {report['night']}, as of {report['as_of']}")
    overview(report, residents)
    if not residents:
        return
    by_key = {e["key"]: e for e in residents}
    key = st.sidebar.radio(
        "Resident", list(by_key), format_func=lambda k: f"{k} · {outcome(by_key[k])}"
    )
    detail(by_key[key])


main()
