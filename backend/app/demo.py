"""Adds three paused example monitors with made-up history: python -m app.demo"""

import math
import random
import time

from . import monitors
from .config import Settings
from .db import Database

EXAMPLES = [
    ("Demo: Orders API", "https://example.com/orders", 180, None),
    ("Demo: Search API", "https://example.org/search", 90, (5.0, 4.2)),
    ("Demo: Payments API", "https://example.net/payments", 320, (0.4, 0.0)),
]


def add_demo(db: Database, now: float) -> None:
    # Example data only, so a predictable random generator is fine.
    rng = random.Random(4)  # noqa: S311  # nosec B311
    for name, url, base, outage in EXAMPLES:
        monitor_id = monitors.save_monitor(
            db,
            {
                "name": name, "url": url, "method": "GET", "expected_status": None,
                "interval_seconds": 300, "timeout_seconds": 10, "enabled": False,
            },
            limit=1000,
        )  # fmt: skip
        with db.connect() as con:
            for i in range(24 * 12):
                at = now - 86400 + (i + 1) * 300
                age = (now - at) / 3600
                down = bool(outage and outage[1] <= age <= outage[0])
                wave = 1 + 0.35 * math.sin(i / 30) + rng.random() * 0.5
                latency = None if down else round(base * wave * (3 if rng.random() > 0.97 else 1))
                con.execute(
                    "INSERT INTO checks (monitor_id, at, ok, status_code, latency_ms, error) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (monitor_id, at, not down, None if down else 200, latency,
                     "Could not connect" if down else None),
                )  # fmt: skip
            still_down = bool(outage and outage[1] == 0)
            if outage:
                con.execute(
                    "INSERT INTO incidents (monitor_id, started_at, ended_at, reason) "
                    "VALUES (?, ?, ?, 'Could not connect')",
                    (monitor_id, now - outage[0] * 3600,
                     None if still_down else now - outage[1] * 3600),
                )  # fmt: skip
            con.execute(
                "UPDATE monitors SET state = ?, last_checked_at = ? WHERE id = ?",
                ("down" if still_down else "up", now, monitor_id),
            )


if __name__ == "__main__":
    add_demo(Database(Settings().database_path), time.time())
    print("Added 3 example monitors. They are paused, so no requests are sent.")
