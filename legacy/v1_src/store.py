"""SQLite storage: the audit record of every analysis, user feedback, and timings for MTTR.

Lists and dicts are stored as JSON text. Uses only the built-in sqlite3 module.
Run from the project root to try it:  python -m src.store
"""
import json
import logging
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

from src.data import load_tickets

DB_FILE = Path(__file__).resolve().parent.parent / "data" / "assistant.db"
VERDICTS = ["useful", "incorrect", "unresolved"]
OUTCOMES = ["answered", "multiple_paths", "needs_clarification", "needs_human_review"]
TICKET_ID_PATTERN = re.compile(r"^INC\d+$")
HANDLED_BY_ASSISTANT = "assistant"
PRIORITIES = ["P1", "P2", "P3", "P4"]

# Shown with the MTTR report, so nobody reads the saving as a like-for-like result.
MTTR_NOTE = ("Manual = hours from ticket created to resolved, from the historical data. "
             "Assisted = hours from ticket created to the analyst's decision on the recommendation. "
             "These end at different points, so the saving is an estimate, not a measured resolution time.")

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    ticket_json TEXT NOT NULL,
    classification_json TEXT NOT NULL,
    similar_json TEXT NOT NULL,
    outcome TEXT NOT NULL,
    recommendation_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
    analysis_id INTEGER NOT NULL REFERENCES analyses(id),
    ticket_id TEXT NOT NULL,
    bm25_rank INTEGER, vector_rank INTEGER, fused_score REAL, rerank_score REAL,
    cited INTEGER NOT NULL DEFAULT 0,
    quote TEXT, reason TEXT
);
CREATE TABLE IF NOT EXISTS feedback (
    analysis_id INTEGER NOT NULL REFERENCES analyses(id),
    target TEXT NOT NULL,
    verdict TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ticket_timing (
    analysis_id INTEGER PRIMARY KEY REFERENCES analyses(id),
    created_at TEXT, recommended_at TEXT, decided_at TEXT, resolved_at TEXT, handled_by TEXT
);
"""


def now() -> str:
    """Takes nothing.
    Returns the current local time as text, e.g. 2026-12-10T14:05:00."""
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    """Takes nothing; opens the database file (creating the folder if needed).
    Returns a connection whose rows can be read like dicts."""
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_FILE)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db() -> None:
    """Takes nothing; creates the four tables if they do not exist yet.
    Returns nothing. Safe to call many times."""
    with closing(connect()) as connection, connection:
        connection.executescript(SCHEMA)


def cited_evidence(recommendation: dict) -> dict:
    """Takes the recommendation part of a result.
    Returns {ticket_id: {"quote": ..., "reason": ...}} for every ticket a path cites (first citation wins)."""
    cited = {}
    for path in recommendation.get("paths") or []:
        for item in path.get("evidence") or []:
            if item.get("ticket_id"):
                cited.setdefault(item["ticket_id"], item)
    return cited


def evidence_rows(analysis_id: int, result: dict) -> list[tuple]:
    """Takes the new analysis id and the result.
    Returns one evidence row per candidate ticket, plus any cited ticket that was not a candidate."""
    cited = cited_evidence(result.get("recommendation") or {})
    candidates = {item["ticket_id"]: item for item in result.get("similar") or [] if item.get("ticket_id")}
    rows = []
    for ticket_id in list(candidates) + [t for t in cited if t not in candidates]:
        item, citation = candidates.get(ticket_id, {}), cited.get(ticket_id, {})
        rows.append((analysis_id, ticket_id, item.get("bm25_rank"), item.get("vector_rank"),
                     item.get("fused_score"), item.get("rerank_score"), int(ticket_id in cited),
                     citation.get("quote"), citation.get("reason")))
    return rows


def check_result(result: dict) -> None:
    """Takes a result from analyze(ticket).
    Returns nothing; raises ValueError if a required part is missing or the outcome is unknown."""
    missing = [key for key in ["ticket", "classification", "outcome"] if key not in result]
    if missing:
        raise ValueError(f"Result is missing: {', '.join(missing)}")
    if result["outcome"] not in OUTCOMES:
        raise ValueError(f"Unknown outcome {result['outcome']!r}; expected one of {OUTCOMES}")


def save_analysis(result: dict) -> int:
    """Takes one result from analyze(ticket), in the team's agreed shape.
    Returns the new analysis id. Writes the analysis, its evidence and its timing in one transaction."""
    check_result(result)
    init_db()
    timestamps = result.get("timestamps") or {}
    created_at = timestamps.get("created_at") or now()
    with closing(connect()) as connection, connection:
        cursor = connection.execute(
            "INSERT INTO analyses (created_at, ticket_json, classification_json, similar_json, outcome, recommendation_json)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (created_at, json.dumps(result["ticket"]), json.dumps(result["classification"]),
             json.dumps(result.get("similar") or []), result["outcome"], json.dumps(result.get("recommendation"))),
        )
        analysis_id = cursor.lastrowid
        connection.executemany("INSERT INTO evidence VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", evidence_rows(analysis_id, result))
        connection.execute(
            "INSERT INTO ticket_timing (analysis_id, created_at, recommended_at, handled_by) VALUES (?, ?, ?, ?)",
            (analysis_id, created_at, timestamps.get("recommended_at"), HANDLED_BY_ASSISTANT),
        )
    return analysis_id


def check_feedback(target: str, verdict: str) -> None:
    """Takes a feedback target and verdict.
    Returns nothing; raises ValueError if either is not allowed."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}, got {verdict!r}")
    if target != "recommendation" and not TICKET_ID_PATTERN.match(target or ""):
        raise ValueError(f"target must be a ticket ID like INC00142 or 'recommendation', got {target!r}")


def save_feedback(analysis_id: int, target: str, verdict: str, comment: str = "") -> None:
    """Takes an analysis id, what the feedback is about (a ticket ID or 'recommendation'), the verdict and a comment.
    Returns nothing. Feedback on the recommendation is the agent's decision, so it also sets decided_at."""
    check_feedback(target, verdict)
    init_db()
    with closing(connect()) as connection, connection:
        if connection.execute("SELECT 1 FROM analyses WHERE id = ?", (analysis_id,)).fetchone() is None:
            raise ValueError(f"No analysis with id {analysis_id}")
        connection.execute("INSERT INTO feedback VALUES (?, ?, ?, ?, ?)", (analysis_id, target, verdict, comment or "", now()))
        if target == "recommendation":
            connection.execute(
                "UPDATE ticket_timing SET decided_at = COALESCE(decided_at, ?) WHERE analysis_id = ?", (now(), analysis_id)
            )


def rows_as_dicts(connection: sqlite3.Connection, sql: str, analysis_id: int) -> list[dict]:
    """Takes an open connection, a SELECT with one ? for the analysis id, and the id.
    Returns the matching rows as plain dicts."""
    return [dict(row) for row in connection.execute(sql, (analysis_id,)).fetchall()]


def get_analysis(analysis_id: int) -> dict:
    """Takes an analysis id.
    Returns the full audit record: the saved result in its original shape, plus id, evidence, feedback and timing."""
    init_db()
    with closing(connect()) as connection:
        row = connection.execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
        if row is None:
            raise ValueError(f"No analysis with id {analysis_id}")
        evidence = rows_as_dicts(connection, "SELECT * FROM evidence WHERE analysis_id = ? ORDER BY rowid", analysis_id)
        feedback = rows_as_dicts(connection, "SELECT * FROM feedback WHERE analysis_id = ? ORDER BY rowid", analysis_id)
        timing = rows_as_dicts(connection, "SELECT * FROM ticket_timing WHERE analysis_id = ?", analysis_id)
    for item in evidence:
        item["cited"] = bool(item["cited"])
    timing = timing[0] if timing else {}
    return {
        "id": row["id"],
        "ticket": json.loads(row["ticket_json"]),
        "classification": json.loads(row["classification_json"]),
        "similar": json.loads(row["similar_json"]),
        "outcome": row["outcome"],
        "recommendation": json.loads(row["recommendation_json"]),
        "timestamps": {"created_at": timing.get("created_at"), "recommended_at": timing.get("recommended_at")},
        "evidence": evidence,
        "feedback": feedback,
        "timing": timing,
    }


def parse_time(text: str) -> datetime:
    """Takes a timestamp as text, with or without a timezone (e.g. '2026-12-10T10:00:00Z').
    Returns it as a local time without timezone, so times from different sources can be subtracted."""
    moment = datetime.fromisoformat(text)
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


def hours_between(start: str, end: str) -> float | None:
    """Takes two timestamps as text, e.g. '2026-09-25 17:08' or '2026-12-10T10:00:00'.
    Returns the hours from start to end, or None if either is missing, unreadable or end is before start."""
    try:
        hours = (parse_time(end) - parse_time(start)).total_seconds() / 3600
    except (TypeError, ValueError):
        return None
    return hours if hours >= 0 else None


def summarize(hours_by_priority: dict) -> dict:
    """Takes {priority: [hours, ...]}.
    Returns the overall mean, the mean per priority (None when empty) and how many were counted, rounded to 2 places."""
    every = [hours for values in hours_by_priority.values() for hours in values]

    def mean(values: list) -> float | None:
        """Takes a list of hours.
        Returns their mean rounded to 2 places, or None for an empty list."""
        return round(sum(values) / len(values), 2) if values else None

    return {
        "overall": mean(every),
        "by_priority": {priority: mean(hours_by_priority.get(priority, [])) for priority in PRIORITIES},
        "count": len(every),
    }


def manual_baseline() -> dict:
    """Takes nothing; reads every resolved ticket in the CSV.
    Returns the mean hours from created_at to resolved_at, overall and per priority."""
    hours_by_priority = defaultdict(list)
    for ticket in load_tickets():
        hours = hours_between(ticket["created_at"], ticket["resolved_at"]) if ticket["status"] == "Resolved" else None
        if hours is not None:
            hours_by_priority[ticket["priority"]].append(hours)
    return summarize(hours_by_priority)


def assisted_times() -> dict:
    """Takes nothing; reads every analysis that has a decision (decided_at) in ticket_timing.
    Returns the mean hours from created_at to decided_at, overall and per predicted priority."""
    init_db()
    with closing(connect()) as connection:
        rows = connection.execute(
            "SELECT t.created_at, t.decided_at, a.classification_json FROM ticket_timing t"
            " JOIN analyses a ON a.id = t.analysis_id WHERE t.decided_at IS NOT NULL"
        ).fetchall()
    hours_by_priority = defaultdict(list)
    for row in rows:
        hours = hours_between(row["created_at"], row["decided_at"])
        if hours is None:
            logger.warning("Skipping a timing row with unreadable times: %s -> %s", row["created_at"], row["decided_at"])
            continue
        hours_by_priority[json.loads(row["classification_json"]).get("priority")].append(hours)
    return summarize(hours_by_priority)


def mttr_report() -> dict:
    """Takes nothing.
    Returns manual MTTR (CSV: created -> resolved) and assisted time (created -> agent's decision), in hours."""
    manual, assisted = manual_baseline(), assisted_times()
    saved = None
    if manual["overall"] and assisted["overall"] is not None:
        saved = round(100 * (manual["overall"] - assisted["overall"]) / manual["overall"], 1)
    return {"unit": "hours", "manual": manual, "assisted": assisted, "time_saved_percent": saved,
            "note": MTTR_NOTE}


SAMPLE_RESULT = {
    "ticket": {"title": "VPN drops in hotel", "description": "SAP disconnects every few minutes", "filters": {}},
    "classification": {"category": "Network", "subcategory": "VPN", "priority": "P2", "assignment_group": "Network Ops",
                       "confidence": {"category": 1.0, "subcategory": 1.0, "priority": 0.6, "assignment_group": 0.8}},
    "similar": [
        {"ticket_id": "INC00216", "title": "SAP connection fails on VPN", "status": "Resolved",
         "bm25_rank": 1, "vector_rank": 2, "fused_score": 0.0325, "rerank_score": 9, "cause_label": "VPN idle timeout"},
        {"ticket_id": "INC00211", "title": "VPN doesn't work from hotel WiFi", "status": "Resolved",
         "bm25_rank": 3, "vector_rank": 1, "fused_score": 0.0323, "rerank_score": 7, "cause_label": "Captive portal"},
    ],
    "outcome": "answered",
    "recommendation": {
        "paths": [{"root_cause": "VPN idle timeout drops the SAP session", "steps": ["Raise the VPN idle timeout"],
                   "evidence": [{"ticket_id": "INC00216", "quote": "session dropped after idle", "reason": "same symptom"}]}],
        "confidence": "high",
        "clarifying_question": None,
    },
    "timestamps": {"created_at": "2026-12-10T10:00:00", "recommended_at": "2026-12-10T10:00:05"},
}


if __name__ == "__main__":
    new_id = save_analysis(SAMPLE_RESULT)
    save_feedback(new_id, "recommendation", "useful", "Fixed it")
    record = get_analysis(new_id)
    print("Saved analysis", new_id)
    print("Read back the same data:", all(record[key] == SAMPLE_RESULT[key] for key in SAMPLE_RESULT))
    print(json.dumps({key: record[key] for key in ["evidence", "feedback", "timing"]}, indent=2))
    print("MTTR report:", json.dumps(mttr_report(), indent=2))
