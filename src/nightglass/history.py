"""Load run reports into SQLite and answer operational questions with the SQL in sql/."""

import json
import sqlite3
from pathlib import Path

from nightglass.config import ROOT

QUERY_DIR = ROOT / "sql"
SCHEMA = """
CREATE TABLE run (id INTEGER PRIMARY KEY, file TEXT, site TEXT, night TEXT, mode TEXT);
CREATE TABLE assessment (
    run_id INTEGER, resident TEXT, status TEXT, band TEXT,
    task_kind TEXT, task_action TEXT, priority TEXT, owner TEXT, handoff_source TEXT
);
CREATE TABLE quality_check (run_id INTEGER, resident TEXT, check_id TEXT, effect TEXT);
CREATE TABLE draft_failure (run_id INTEGER, resident TEXT, draft INTEGER, check_id TEXT);
"""


def load(directory: Path) -> sqlite3.Connection:
    """An in-memory database of every report in `directory`, oldest first."""
    database = sqlite3.connect(":memory:")
    database.executescript(SCHEMA)
    paths = sorted(directory.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name))
    for run_id, path in enumerate(paths, 1):
        report = json.loads(path.read_text(encoding="utf-8"))
        row = (run_id, path.name, report["site"], report["night"], report["llm"]["mode"])
        database.execute("INSERT INTO run VALUES (?, ?, ?, ?, ?)", row)
        for group in report["unmatched"]:
            task = group["task"]
            database.execute(
                "INSERT INTO assessment VALUES (?, NULL, NULL, NULL, ?, ?, ?, ?, NULL)",
                (run_id, task["kind"], task["action"], task["priority"], task["owner"]),
            )
        for entry in report["residents"]:
            task, handoff = entry["task"] or {}, entry["handoff"] or {}
            who = (run_id, entry["key"])
            database.execute(
                "INSERT INTO assessment VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                who
                + (
                    entry["status"],
                    entry["score"]["band"] if entry["score"] else None,
                    task.get("kind"),
                    task.get("action"),
                    task.get("priority"),
                    task.get("owner"),
                    handoff.get("source"),
                ),
            )
            database.executemany(
                "INSERT INTO quality_check VALUES (?, ?, ?, ?)",
                [who + (c["id"], c["effect"]) for c in entry["checks"]],
            )
            database.executemany(
                "INSERT INTO draft_failure VALUES (?, ?, ?, ?)",
                [
                    who + (number, check_id)
                    for number, attempt in enumerate(handoff.get("attempts", []), 1)
                    for check_id in sorted({f["id"] for f in attempt["failures"]})
                ],
            )
    return database


def table(cursor: sqlite3.Cursor) -> str:
    header = [column[0] for column in cursor.description]
    rows = [["" if v is None else str(v) for v in row] for row in cursor.fetchall()]
    if not rows:
        return "(no rows)"
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    return "\n".join(
        "  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip()
        for row in [header, *rows]
    )


def answers(directory: Path) -> str:
    """Each query file starts with a comment line saying what it answers."""
    database = load(directory)
    sections = []
    for path in sorted(QUERY_DIR.glob("*.sql")):
        query = path.read_text(encoding="utf-8")
        title = query.splitlines()[0].removeprefix("--").strip()
        sections.append(f"## {title} (sql/{path.name})\n{table(database.execute(query))}")
    database.close()
    return "\n\n".join(sections)
