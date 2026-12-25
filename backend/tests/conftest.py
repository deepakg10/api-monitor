import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.main import create_app

PASSWORD = "correct-horse-battery"
MONITOR = {"name": "Shop", "url": "https://shop.example/health"}


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None, admin_password=PASSWORD, database_path=str(tmp_path / "test.db")
    )


@pytest.fixture
def db(settings):
    return Database(settings.database_path)


@pytest.fixture
def client(settings):
    app = create_app(settings, run_scheduler=False)
    headers = {"x-requested-with": "app"}
    with TestClient(app, base_url="http://localhost", headers=headers) as test_client:
        yield test_client


@pytest.fixture
def signed_in(client):
    assert client.post("/api/login", json={"password": PASSWORD}).status_code == 204
    return client
