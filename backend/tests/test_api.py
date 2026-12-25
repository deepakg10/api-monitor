import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.checker import Result
from app.config import Settings
from app.demo import add_demo
from app.main import create_app

from .conftest import MONITOR, PASSWORD


def test_short_password_stops_the_server_from_starting():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, admin_password="short")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/monitors"),
        ("POST", "/api/monitors"),
        ("PUT", "/api/monitors/1"),
        ("DELETE", "/api/monitors/1"),
        ("POST", "/api/monitors/1/check"),
        ("GET", "/api/monitors/1/history"),
        ("POST", "/api/logout"),
    ],
)
def test_everything_needs_a_login(client, method, path):
    assert client.request(method, path, json=MONITOR).status_code == 401


def test_health_is_public_and_has_security_headers(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers["x-frame-options"] == "DENY"


def test_session_cookie_is_protected(client):
    cookie = client.post("/api/login", json={"password": PASSWORD}).headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie


def test_logout_ends_the_session_on_the_server(signed_in):
    token = signed_in.cookies["monitor_session"]
    assert signed_in.get("/api/monitors").status_code == 200
    assert signed_in.post("/api/logout").status_code == 204
    signed_in.cookies.set("monitor_session", token)
    assert signed_in.get("/api/monitors").status_code == 401


def test_expired_session_is_refused(settings):
    settings.session_hours = -1
    app = create_app(settings, run_scheduler=False)
    client = TestClient(app, base_url="http://localhost", headers={"x-requested-with": "app"})
    login = client.post("/api/login", json={"password": PASSWORD})
    value = login.headers["set-cookie"].split("=", 1)[1].split(";")[0]
    client.cookies.set("monitor_session", value)
    assert client.get("/api/monitors").status_code == 401


def test_login_attempts_are_limited(client):
    codes = [client.post("/api/login", json={"password": "wrong"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_cross_site_requests_are_refused(signed_in):
    response = signed_in.post("/api/monitors", json=MONITOR, headers={"x-requested-with": ""})
    assert response.status_code == 403


def test_add_change_and_delete(signed_in):
    created = signed_in.post("/api/monitors", json=MONITOR)
    assert created.status_code == 201
    monitor = created.json()
    assert (monitor["state"], monitor["uptime_24h"], monitor["interval_seconds"]) == (
        "unknown", None, 60,
    )  # fmt: skip
    path = f"/api/monitors/{monitor['id']}"
    changed = signed_in.put(path, json={**MONITOR, "name": " Store ", "enabled": False}).json()
    assert (changed["name"], changed["enabled"]) == ("Store", False)
    assert signed_in.delete(path).status_code == 204
    assert signed_in.delete(path).status_code == 404
    assert signed_in.put(path, json=MONITOR).status_code == 404
    assert signed_in.get(path + "/history").status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"name": "  "},
        {"name": "a\r\nBcc: x@example.com"},
        {"url": "file:///etc/passwd"},
        {"url": "https://user:pw@shop.example"},
        {"url": "http://"},
        {"url": "http://[broken"},
        {"url": "http://a b.example"},
        {"method": "DELETE"},
        {"interval_seconds": 1},
        {"timeout_seconds": 600},
        {"expected_status": 42},
    ],
)
def test_bad_input_is_refused(signed_in, change):
    assert signed_in.post("/api/monitors", json={**MONITOR, **change}).status_code == 422


def test_monitor_limit(settings):
    settings.max_monitors = 1
    app = create_app(settings, run_scheduler=False)
    client = TestClient(app, base_url="http://localhost", headers={"x-requested-with": "app"})
    client.post("/api/login", json={"password": PASSWORD})
    codes = [client.post("/api/monitors", json=MONITOR).status_code for _ in range(2)]
    assert codes == [201, 409]


def test_check_now(signed_in):
    async def fake_check(*args):
        return Result(True, 200, 12.5)

    signed_in.app.state.scheduler.check = fake_check
    monitor_id = signed_in.post("/api/monitors", json=MONITOR).json()["id"]
    monitor = signed_in.post(f"/api/monitors/{monitor_id}/check").json()
    assert (monitor["state"], monitor["uptime_24h"], monitor["average_ms"]) == ("up", 100, 12.5)
    history = signed_in.get(f"/api/monitors/{monitor_id}/history?hours=1").json()
    assert history["slots"][-1]["checks"] == 1
    assert history["answers"] == [{"answer": "200", "count": 1}]
    assert signed_in.get(f"/api/monitors/{monitor_id}/history?hours=5").status_code == 422


def test_demo_data(signed_in, db):
    add_demo(db, time.time())
    found = signed_in.get("/api/monitors").json()["monitors"]
    assert [m["state"] for m in found] == ["up", "down", "up"]
    assert not any(m["enabled"] for m in found)
