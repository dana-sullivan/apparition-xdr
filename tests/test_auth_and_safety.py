import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apparition.config import Settings
from apparition.errors import ConfigError
from apparition.seed import DEMO_USERS
from apparition.telemetry import append_jsonl, clean_details
from tests.conftest import auth_header, events

ROOT = Path(__file__).resolve().parents[1]


def test_default_bind_is_loopback_only():
    settings = Settings.from_env(environ={}, dotenv_path=None)
    assert settings.host == "127.0.0.1"
    assert settings.allow_remote_bind is False
    assert settings.webhook_url == ""
    assert settings.syslog_host == ""
    assert settings.telemetry_max_bytes == 100 * 1024 * 1024
    assert settings.telemetry_backups == 9
    assert settings.telemetry_db_max_rows == 400_000


def test_public_bind_requires_opt_in():
    with pytest.raises(ConfigError, match="Refusing to bind"):
        Settings.from_env(environ={"APPARITION_HOST": "0.0.0.0"}, dotenv_path=None)
    allowed = Settings.from_env(
        environ={"APPARITION_HOST": "0.0.0.0", "APPARITION_ALLOW_REMOTE_BIND": "1"},
        dotenv_path=None,
    )
    assert allowed.host == "0.0.0.0"
    assert allowed.allow_remote_bind is True


def test_dotenv_does_not_override_environment(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("APPARITION_HOST=0.0.0.0\nAPPARITION_PORT=9999\n", encoding="utf-8")
    settings = Settings.from_env(
        environ={"APPARITION_HOST": "127.0.0.1"},
        dotenv_path=dotenv,
    )
    assert settings.host == "127.0.0.1"
    assert settings.port == 9999


def test_login_success_failure_and_password_not_logged(client, settings):
    bad = client.post("/api/v1/auth/login", json={"username": "analyst", "password": "WrongPassword!99"})
    assert bad.status_code == 401
    assert bad.json()["ok"] is False
    log = settings.telemetry_path.read_text(encoding="utf-8")
    assert "WrongPassword!99" not in log

    good = client.post("/api/v1/auth/login", json={"username": "analyst", "password": "ApparitionAnalyst!24"})
    assert good.status_code == 200
    token = good.json()["data"]["token"]
    assert good.json()["data"]["user"]["role"] == "analyst"
    assert "ApparitionAnalyst!24" not in settings.telemetry_path.read_text(encoding="utf-8")

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["data"]["username"] == "analyst"

    logout = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout.json()["data"]["revoked"] is True
    denied = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 401

    failures = [event for event in events(client, action="auth.login", result="failure") if event["actor"] == "analyst"]
    assert failures
    assert failures[0]["source"] == "api"
    assert "timestamp" in failures[0] and failures[0]["timestamp"].endswith("Z")
    assert failures[0]["request_id"]
    assert failures[0]["session_id"]


def test_bad_api_key_is_recorded_without_the_key(client, settings):
    response = client.get("/api/v1/alerts", headers={"X-API-Key": "hk_demo_not_a_real_key"})
    assert response.status_code == 401
    text = settings.telemetry_path.read_text(encoding="utf-8")
    assert "hk_demo_not_a_real_key" not in text
    matches = [event for event in events(client, action="auth.api_key", result="failure")]
    assert matches
    assert matches[0]["details"]["reason"] == "bad_api_key"


def test_viewer_denial_is_recorded(client):
    response = client.post("/api/v1/alerts/1/acknowledge", headers=auth_header("viewer"))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    denied = events(client, action="permission.denied", result="denied")
    assert any(event["actor"] == "viewer" for event in denied)


def test_api_key_use_is_recorded(client):
    response = client.get("/api/v1/hosts", headers=auth_header("analyst"))
    assert response.status_code == 200
    assert response.headers["x-apparition-simulation"] == "1"
    used = [event for event in events(client, action="auth.api_key") if event["actor"] == "analyst" and event["result"] == "success"]
    assert used
    assert used[0]["source"] == "api"


def test_html_login_and_pages(client):
    page = client.get("/login")
    assert page.status_code == 200
    assert "Apparition" in page.text
    assert "ApparitionAnalyst!24" in page.text
    failed = client.post("/login", data={"username": "viewer", "password": "nope"}, follow_redirects=False)
    assert failed.status_code == 401
    signed = client.post(
        "/login",
        data={"username": "analyst", "password": "ApparitionAnalyst!24"},
        follow_redirects=True,
    )
    assert signed.status_code == 200
    assert "Detection queue" in signed.text
    alerts = client.get("/alerts")
    assert alerts.status_code == 200
    assert "srv-mail-01" in alerts.text
    telemetry = client.get("/telemetry")
    assert "auth.login" in telemetry.text or "page.view" in telemetry.text
    hosts = client.get("/hosts")
    assert "wkstn-design-07" in hosts.text


def test_docs_are_local(client):
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "openapi.json" in docs.text
    assert "cdn.jsdelivr.net" not in docs.text
    assert "unpkg.com" not in docs.text
    spec = client.get("/openapi.json")
    assert spec.status_code == 200
    paths = spec.json()["paths"]
    for path in (
        "/api/v1/auth/login",
        "/api/v1/alerts/{alert_id}/acknowledge",
        "/api/v1/hosts/{host_id}/isolate",
        "/api/v1/hosts/{host_id}/scan",
        "/api/v1/incidents",
        "/api/v1/users/{user_id}/rotate-key",
        "/api/v1/telemetry",
    ):
        assert path in paths
    assert "cdn." not in json.dumps(spec.json())


def test_readme_documents_safety_and_credentials():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "## Safety" in readme
    assert "127.0.0.1" in readme
    assert "APPARITION_ALLOW_REMOTE_BIND" in readme
    assert "APPARITION_WEBHOOK_URL" in readme
    for person in DEMO_USERS:
        assert person.username in readme
        assert person.password in readme
        assert person.api_key in readme


def test_rotation_and_redaction(tmp_path):
    path = tmp_path / "telemetry.jsonl"
    line = {"id": 1, "timestamp": "2026-11-24T00:00:00.000Z", "actor": "a", "source": "api",
            "source_ip": "127.0.0.1", "user_agent": "test", "action": "demo", "target": "t",
            "result": "success", "session_id": "s", "request_id": "r", "details": {}}
    raw = json.dumps(line).encode("utf-8")
    for index in range(6):
        line["id"] = index
        append_jsonl(path, line, max_bytes=len(raw) + 8, backups=2)
    assert path.exists()
    assert path.stat().st_size <= len(raw) + 8
    assert path.with_name("telemetry.jsonl.1").exists()
    assert path.with_name("telemetry.jsonl.2").exists()
    assert not path.with_name("telemetry.jsonl.3").exists()
    cleaned = clean_details({"password": "secret", "note": "ok"})
    assert cleaned["password"] == "[redacted]"
    assert cleaned["note"] == "ok"


def test_data_dir_must_stay_inside_the_project():
    with pytest.raises(ConfigError, match="inside this project"):
        Settings.from_env(environ={"APPARITION_DATA_DIR": "/tmp/apparition-outside"}, dotenv_path=None)
    with pytest.raises(ConfigError, match="inside this project"):
        Settings.from_env(environ={"APPARITION_DATA_DIR": "../outside-the-repo"}, dotenv_path=None)
    inside = Settings.from_env(environ={"APPARITION_DATA_DIR": "data"}, dotenv_path=None)
    assert inside.data_dir == (ROOT / "data").resolve()


def test_no_outbound_on_normal_actions(client, monkeypatch):
    called = {"http": 0, "socket": 0}

    class FakeConn:
        def __init__(self, *args, **kwargs):
            called["http"] += 1
            raise AssertionError("webhook connection opened")

    class FakeSocket:
        def __init__(self, *args, **kwargs):
            called["socket"] += 1
            raise AssertionError("syslog socket opened")

    monkeypatch.setattr("apparition.telemetry.http.client.HTTPConnection", FakeConn)
    monkeypatch.setattr("apparition.telemetry.http.client.HTTPSConnection", FakeConn)
    monkeypatch.setattr("apparition.telemetry.socket.socket", FakeSocket)
    host = client.get("/api/v1/hosts", headers=auth_header("analyst")).json()["data"]
    target = next(item for item in host if item["status"] == "online")
    scanned = client.post(f"/api/v1/hosts/{target['id']}/scan", headers=auth_header("analyst"))
    assert scanned.status_code == 200
    assert scanned.json()["data"]["last_scan"]["mode"] == "simulated"
    assert "Simulated scan" in scanned.json()["data"]["last_scan"]["summary"]
    assert called == {"http": 0, "socket": 0}


def test_webhook_forwards_only_when_configured(tmp_path, monkeypatch):
    from apparition.main import create_app

    captured = []

    class FakeResponse:
        status = 204

        def read(self, _n=0):
            return b""

    class FakeConn:
        def __init__(self, host, port=80, timeout=0):
            self.host = host
            self.port = port

        def request(self, method, path, body=None, headers=None):
            captured.append((self.host, self.port, path, body))

        def getresponse(self):
            return FakeResponse()

        def close(self):
            return None

    monkeypatch.setattr("apparition.telemetry.http.client.HTTPConnection", FakeConn)
    monkeypatch.setattr("apparition.telemetry.http.client.HTTPSConnection", FakeConn)
    settings = Settings.for_tests(tmp_path / "hook", webhook_url="http://127.0.0.1:9/hook")
    app = create_app(settings)
    with TestClient(app) as test_client:
        test_client.get("/api/v1/health")
        test_client.get("/api/v1/auth/me", headers=auth_header("viewer"))
    app.state.db.close()
    assert captured
    assert all(host == "127.0.0.1" and port == 9 and path == "/hook" for host, port, path, _body in captured)
    assert any(b"auth.api_key" in body for _host, _port, _path, body in captured)
