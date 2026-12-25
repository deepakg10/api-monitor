"""Stores monitors and results, and works out uptime, response times and incidents."""

import math
import sqlite3

from .checker import Result
from .db import Database

RECENT_CHECKS = 40
HISTORY_BUCKETS = 48


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * percent / 100) - 1)]


def due_monitors(db: Database, now: float) -> list[dict]:
    with db.connect() as con:
        rows = con.execute(
            "SELECT * FROM monitors WHERE enabled = 1 AND "
            "(last_checked_at IS NULL OR last_checked_at + interval_seconds <= ?) "
            "ORDER BY last_checked_at",
            (now,),
        ).fetchall()
    return [dict(r) for r in rows]


def record_result(
    db: Database, monitor_id: int, result: Result, now: float, failures_before_alert: int
) -> dict | None:
    """Saves a check. Returns an event when the monitor goes down or comes back."""
    with db.connect() as con:
        con.execute("BEGIN IMMEDIATE")  # two checks of one monitor cannot both open an incident
        monitor = con.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchone()
        if monitor is None:  # deleted while the check was running
            return None
        con.execute(
            "INSERT INTO checks (monitor_id, at, ok, status_code, latency_ms, error) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (monitor_id, now, result.ok, result.status_code, result.latency_ms, result.error),
        )
        streak = 0 if result.ok else monitor["fail_streak"] + 1
        state, event = monitor["state"], None

        if result.ok and state != "up":
            if state == "down":
                started = con.execute(
                    "SELECT started_at FROM incidents WHERE monitor_id = ? AND ended_at IS NULL",
                    (monitor_id,),
                ).fetchone()
                con.execute(
                    "UPDATE incidents SET ended_at = ? WHERE monitor_id = ? AND ended_at IS NULL",
                    (now, monitor_id),
                )
                event = {"type": "up", "seconds": now - started["started_at"] if started else 0}
            state = "up"
        elif not result.ok and state != "down" and streak >= failures_before_alert:
            state = "down"
            con.execute(
                "INSERT INTO incidents (monitor_id, started_at, reason) VALUES (?, ?, ?)",
                (monitor_id, now, result.error or "Failed"),
            )
            event = {"type": "down", "reason": result.error or "Failed"}

        con.execute(
            "UPDATE monitors SET state = ?, fail_streak = ?, last_checked_at = ? WHERE id = ?",
            (state, streak, now, monitor_id),
        )
    if event:
        event |= {"name": monitor["name"], "url": monitor["url"]}
    return event


def _summary(con: sqlite3.Connection, monitor: sqlite3.Row, now: float) -> dict:
    rows = con.execute(
        "SELECT ok, latency_ms FROM checks WHERE monitor_id = ? AND at > ?",
        (monitor["id"], now - 86400),
    ).fetchall()
    recent = con.execute(
        "SELECT at, ok, status_code, latency_ms, error FROM checks WHERE monitor_id = ? "
        "ORDER BY at DESC LIMIT ?",
        (monitor["id"], RECENT_CHECKS),
    ).fetchall()
    latencies = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    return {
        **dict(monitor),
        "enabled": bool(monitor["enabled"]),
        "uptime_24h": round(100 * sum(r["ok"] for r in rows) / len(rows), 2) if rows else None,
        "average_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "p95_ms": percentile(latencies, 95),
        "recent": [{**dict(r), "ok": bool(r["ok"])} for r in reversed(recent)],
    }


def list_monitors(db: Database, now: float) -> list[dict]:
    with db.connect() as con:
        rows = con.execute("SELECT * FROM monitors ORDER BY name COLLATE NOCASE, id").fetchall()
        return [_summary(con, row, now) for row in rows]


def get_monitor(db: Database, monitor_id: int, now: float) -> dict | None:
    with db.connect() as con:
        row = con.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchone()
        return _summary(con, row, now) if row else None


def save_monitor(db: Database, data: dict, limit: int, monitor_id: int | None = None) -> int | None:
    """Adds or changes a monitor. Returns None when it is missing or the limit is reached."""
    values = {
        key: data[key]
        for key in (
            "name", "url", "method", "expected_status",
            "interval_seconds", "timeout_seconds", "enabled",
        )
    }  # fmt: skip
    with db.connect() as con:
        if monitor_id is None:
            cursor = con.execute(
                "INSERT INTO monitors (name, url, method, expected_status, interval_seconds, "
                "timeout_seconds, enabled) SELECT :name, :url, :method, :expected_status, "
                ":interval_seconds, :timeout_seconds, :enabled "
                "WHERE (SELECT COUNT(*) FROM monitors) < :limit",
                {**values, "limit": limit},
            )
            return cursor.lastrowid if cursor.rowcount == 1 else None
        cursor = con.execute(
            "UPDATE monitors SET name = :name, url = :url, method = :method, "
            "expected_status = :expected_status, interval_seconds = :interval_seconds, "
            "timeout_seconds = :timeout_seconds, enabled = :enabled WHERE id = :id",
            {**values, "id": monitor_id},
        )
        return monitor_id if cursor.rowcount == 1 else None


def delete_monitor(db: Database, monitor_id: int) -> bool:
    with db.connect() as con:
        return con.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,)).rowcount == 1


def history(db: Database, monitor_id: int, hours: int, now: float) -> dict:
    """Response times in equal time slots, plus status codes and incidents for the period."""
    size = hours * 3600 / HISTORY_BUCKETS
    start = now - hours * 3600
    with db.connect() as con:
        checks = con.execute(
            "SELECT at, ok, status_code, latency_ms, error FROM checks "
            "WHERE monitor_id = ? AND at > ? AND at <= ?",
            (monitor_id, start, now),
        ).fetchall()
        incidents = con.execute(
            "SELECT started_at, ended_at, reason FROM incidents WHERE monitor_id = ? "
            "AND (ended_at IS NULL OR ended_at > ?) ORDER BY started_at DESC LIMIT 50",
            (monitor_id, start),
        ).fetchall()

    slots: list[dict] = [{"times": [], "failed": 0, "checks": 0} for _ in range(HISTORY_BUCKETS)]
    answers: dict[str, int] = {}
    for check in checks:
        slot = slots[min(int((check["at"] - start) / size), HISTORY_BUCKETS - 1)]
        slot["checks"] += 1
        slot["failed"] += not check["ok"]
        if check["latency_ms"] is not None:
            slot["times"].append(check["latency_ms"])
        answer = str(check["status_code"] or check["error"])
        answers[answer] = answers.get(answer, 0) + 1

    return {
        "hours": hours,
        "slots": [
            {
                "at": start + i * size,
                "average_ms": round(sum(s["times"]) / len(s["times"]), 1) if s["times"] else None,
                "p95_ms": percentile(s["times"], 95),
                "failed": s["failed"],
                "checks": s["checks"],
            }
            for i, s in enumerate(slots)
        ],
        "answers": [
            {"answer": a, "count": c} for a, c in sorted(answers.items(), key=lambda x: -x[1])
        ],
        "incidents": [dict(i) for i in incidents],
    }


def delete_old_checks(db: Database, before: float) -> int:
    with db.connect() as con:
        con.execute("DELETE FROM incidents WHERE ended_at < ?", (before,))
        return con.execute("DELETE FROM checks WHERE at < ?", (before,)).rowcount
