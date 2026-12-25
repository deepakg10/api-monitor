import asyncio
import smtplib
import time

import pytest

from app import monitors
from app.alerts import send_alert
from app.checker import Result
from app.scheduler import Scheduler, describe

NOW = 1_800_000_000.0
GOOD = Result(True, 200, 100.0)
BAD = Result(False, 500, 50.0, "Unexpected status 500")


def add(db, **changes):
    data = {
        "name": "Shop", "url": "https://shop.example", "method": "GET", "expected_status": None,
        "interval_seconds": 60, "timeout_seconds": 5, "enabled": True, **changes,
    }  # fmt: skip
    return monitors.save_monitor(db, data, limit=10)


def record(db, monitor_id, results, start=NOW, threshold=2):
    return [
        monitors.record_result(db, monitor_id, r, start + i * 60, threshold)
        for i, r in enumerate(results)
    ]


def test_alert_only_after_repeated_failures_and_once_per_outage(db):
    events = record(db, add(db), [GOOD, BAD, GOOD, BAD, BAD, BAD, GOOD, GOOD])
    assert [e and e["type"] for e in events] == [
        None, None, None, None, "down", None, "up", None,
    ]  # fmt: skip
    assert events[4]["reason"] == "Unexpected status 500"
    assert events[6]["seconds"] == 120


def test_first_success_is_not_an_event(db):
    assert record(db, add(db), [GOOD]) == [None]


def test_result_for_a_deleted_monitor_is_ignored(db):
    monitor_id = add(db)
    monitors.delete_monitor(db, monitor_id)
    assert record(db, monitor_id, [BAD]) == [None]


def test_summary(db):
    monitor_id = add(db)
    record(db, monitor_id, [GOOD, GOOD, GOOD, Result(False, error="Could not connect")])
    summary = monitors.get_monitor(db, monitor_id, NOW + 600)
    assert (summary["uptime_24h"], summary["average_ms"], summary["p95_ms"]) == (75, 100, 100)
    assert [c["ok"] for c in summary["recent"]] == [True, True, True, False]


def test_percentile():
    assert monitors.percentile([], 95) is None
    assert monitors.percentile([5], 95) == 5
    assert monitors.percentile(list(range(1, 101)), 95) == 95


def test_due_monitors(db):
    first, _ = add(db), add(db, enabled=False)
    assert [m["id"] for m in monitors.due_monitors(db, NOW)] == [first]
    record(db, first, [GOOD])
    assert monitors.due_monitors(db, NOW + 59) == []
    assert len(monitors.due_monitors(db, NOW + 60)) == 1


def test_history(db):
    monitor_id = add(db)
    record(db, monitor_id, [GOOD, BAD, BAD], start=NOW - 3000)
    history = monitors.history(db, monitor_id, 1, NOW)
    assert len(history["slots"]) == 48
    assert sum(s["checks"] for s in history["slots"]) == 3
    assert sum(s["failed"] for s in history["slots"]) == 2
    assert history["answers"][0] == {"answer": "500", "count": 2}
    assert history["incidents"][0]["ended_at"] is None


def test_old_checks_are_deleted(db):
    monitor_id = add(db)
    record(db, monitor_id, [GOOD, GOOD])
    assert monitors.delete_old_checks(db, NOW + 30) == 1


def test_deleting_a_monitor_deletes_its_checks(db):
    monitor_id = add(db)
    record(db, monitor_id, [BAD, BAD])
    monitors.delete_monitor(db, monitor_id)
    with db.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM checks").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 0


def test_failed_transaction_is_undone(db):
    with pytest.raises(RuntimeError), db.connect() as con:
        con.execute("INSERT INTO sessions VALUES ('a', 1)")
        raise RuntimeError
    with db.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_scheduler_runs_due_checks_and_sends_alerts(db, settings):
    settings.failures_before_alert = 1
    sent = []

    async def main():
        finish = asyncio.Event()

        async def failing(*args):
            await finish.wait()
            return BAD

        scheduler = Scheduler(settings, db, failing, lambda s, *message: sent.append(message))
        await scheduler.tick()
        await scheduler.tick()  # must not start a second check
        assert len(scheduler.running) == 1
        finish.set()
        await asyncio.gather(*scheduler.running.values())
        assert scheduler.running == {}

    monitor_id = add(db)
    asyncio.run(main())
    assert sent == [("DOWN: Shop", "https://shop.example\n\nUnexpected status 500")]
    assert len(monitors.get_monitor(db, monitor_id, time.time())["recent"]) == 1


def test_scheduler_survives_a_crashing_check(db, settings):
    async def broken(*args):
        raise RuntimeError("bug")

    async def main():
        scheduler = Scheduler(settings, db, broken)
        loop = asyncio.create_task(scheduler.run())
        await asyncio.sleep(0.3)
        assert not loop.done()
        assert scheduler.running == {}
        loop.cancel()

    add(db)
    asyncio.run(main())


def test_scheduler_stops_running_checks(db, settings):
    async def slow(*args):
        await asyncio.sleep(60)

    async def main():
        scheduler = Scheduler(settings, db, slow)
        await scheduler.tick()
        await scheduler.stop()
        assert scheduler.running == {}

    add(db)
    asyncio.run(asyncio.wait_for(main(), 5))


def test_recovery_message():
    event = {"type": "up", "name": "Shop", "url": "https://shop.example", "seconds": 20}
    assert describe(event)[0] == "UP: Shop"
    assert describe(event)[1].endswith("about 1 minute.")
    assert describe({**event, "seconds": 300})[1].endswith("about 5 minutes.")


class FakeSMTP:
    log: list = []

    def __init__(self, host, port, timeout):
        self.log.append((host, port))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def starttls(self, context):
        self.log.append("tls" if context.check_hostname else "unsafe")

    def login(self, user, password):
        self.log.append(user)

    def send_message(self, message):
        self.log.append((message["Subject"], message["To"]))


def with_email(settings):
    return settings.model_copy(
        update={
            "smtp_host": "smtp.example", "smtp_username": "bot",
            "alert_from": "a@example.com", "alert_to": "b@example.com",
        }
    )  # fmt: skip


def test_alert_email_uses_verified_tls(settings):
    FakeSMTP.log.clear()
    assert send_alert(with_email(settings), "DOWN: Shop", "x", FakeSMTP)
    assert FakeSMTP.log == [
        ("smtp.example", 587), "tls", "bot", ("DOWN: Shop", "b@example.com"),
    ]  # fmt: skip


def test_alert_problems_do_not_raise(settings):
    def refuse(*args, **kwargs):
        raise smtplib.SMTPServerDisconnected

    assert not send_alert(settings, "x", "x", refuse)
    assert not send_alert(with_email(settings), "x", "x", refuse)
    assert not send_alert(with_email(settings), "bad\nBcc: x", "x", FakeSMTP)
