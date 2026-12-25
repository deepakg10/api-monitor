"""Background loop that runs every check when it is due."""

import asyncio
import contextlib
import logging
import time

from . import monitors
from .alerts import send_alert
from .checker import Result, run_check
from .config import Settings
from .db import Database

log = logging.getLogger(__name__)
TICK_SECONDS = 2
CLEANUP_SECONDS = 3600


def describe(event: dict) -> tuple[str, str]:
    """The subject and body of an alert email."""
    if event["type"] == "down":
        return f"DOWN: {event['name']}", f"{event['url']}\n\n{event['reason']}"
    minutes = max(1, round(event["seconds"] / 60))
    unit = "minute" if minutes == 1 else "minutes"
    return f"UP: {event['name']}", f"{event['url']}\n\nBack after about {minutes} {unit}."


class Scheduler:
    def __init__(self, settings: Settings, db: Database, check=run_check, alert=send_alert) -> None:
        self.settings = settings
        self.db = db
        self.check = check
        self.alert = alert
        self.slots = asyncio.Semaphore(settings.max_parallel_checks)
        self.running: dict[int, asyncio.Task] = {}
        self.last_cleanup = 0.0

    async def check_now(self, monitor: dict) -> Result:
        async with self.slots:
            result = await self.check(
                monitor["url"],
                monitor["method"],
                monitor["expected_status"],
                monitor["timeout_seconds"],
                self.settings.allow_private_targets,
            )
        event = await asyncio.to_thread(
            monitors.record_result,
            self.db,
            monitor["id"],
            result,
            time.time(),
            self.settings.failures_before_alert,
        )
        if event:
            log.info("%s is %s", event["name"], event["type"])
            await asyncio.to_thread(self.alert, self.settings, *describe(event))
        return result

    async def tick(self) -> None:
        """Starts every check that is due and is not already running."""
        now = time.time()
        for monitor in await asyncio.to_thread(monitors.due_monitors, self.db, now):
            if monitor["id"] not in self.running:
                task = asyncio.create_task(self._guarded(monitor))
                self.running[monitor["id"]] = task
        if now - self.last_cleanup > CLEANUP_SECONDS:
            self.last_cleanup = now
            before = now - self.settings.retention_days * 86400
            await asyncio.to_thread(monitors.delete_old_checks, self.db, before)

    async def _guarded(self, monitor: dict) -> None:
        try:
            await self.check_now(monitor)
        except Exception:
            log.exception("Check of monitor %s failed to run", monitor["id"])
        finally:
            self.running.pop(monitor["id"], None)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # a locked database, for example, must not end monitoring
                log.exception("Scheduler error")
            await asyncio.sleep(TICK_SECONDS)

    async def stop(self) -> None:
        tasks = list(self.running.values())
        for task in tasks:
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.gather(*tasks, return_exceptions=True)
