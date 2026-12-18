import pytest
from fastapi.testclient import TestClient

from apparition.config import Settings
from apparition.main import create_app
from apparition.seed import DEMO_USERS


@pytest.fixture()
def settings(tmp_path):
    return Settings.for_tests(tmp_path / "data")


@pytest.fixture()
def app(settings):
    application = create_app(settings)
    yield application
    application.state.db.close()


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def auth_header(user: str) -> dict:
    person = next(item for item in DEMO_USERS if item.username == user)
    return {"X-API-Key": person.api_key}


def events(client, **params):
    response = client.get("/api/v1/telemetry", headers=auth_header("admin"), params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]
