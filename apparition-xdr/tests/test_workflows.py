from apparition.seed import DEMO_USERS
from tests.conftest import auth_header, events


def test_alert_lifecycle(client):
    headers = auth_header("analyst")
    listing = client.get("/api/v1/alerts", headers=headers, params={"status": "open"})
    assert listing.status_code == 200
    alert = listing.json()["data"][0]
    acknowledged = client.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=headers)
    assert acknowledged.status_code == 200
    assert acknowledged.json()["data"]["status"] == "acknowledged"
    directory = client.get("/api/v1/directory", headers=headers).json()["data"]
    assignee = next(person for person in directory if person["username"] == "analyst")
    assigned = client.post(
        f"/api/v1/alerts/{alert['id']}/assign",
        headers=headers,
        json={"assignee_id": assignee["id"]},
    )
    assert assigned.status_code == 200
    assert assigned.json()["data"]["status"] == "assigned"
    escalated = client.post(
        f"/api/v1/alerts/{alert['id']}/escalate",
        headers=headers,
        json={"note": "Simulated escalation"},
    )
    assert escalated.status_code == 200
    closed = client.post(
        f"/api/v1/alerts/{alert['id']}/close",
        headers=headers,
        json={"reason": "Closed in the simulation"},
    )
    assert closed.status_code == 200
    assert closed.json()["data"]["status"] == "closed"
    again = client.post(f"/api/v1/alerts/{alert['id']}/acknowledge", headers=headers)
    assert again.status_code == 409
    recorded = events(client, action="alert.acknowledge", actor="analyst")
    assert any(event["result"] == "success" and event["target"] == f"alert:{alert['id']}" for event in recorded)


def test_ui_source_header(client):
    client.post("/login", data={"username": "analyst", "password": "ApparitionAnalyst!24"})
    listing = client.get("/api/v1/alerts", params={"status": "open"})
    alert_id = listing.json()["data"][0]["id"]
    response = client.post(
        f"/api/v1/alerts/{alert_id}/acknowledge",
        headers={"X-Apparition-Source": "ui"},
    )
    assert response.status_code == 200
    recorded = events(client, action="alert.acknowledge", actor="analyst")
    match = next(event for event in recorded if event["target"] == f"alert:{alert_id}" and event["result"] == "success")
    assert match["source"] == "ui"
    assert match["details"]["auth_method"] == "cookie"


def test_host_isolate_scan_and_forensics(client):
    headers = auth_header("analyst")
    hosts = client.get("/api/v1/hosts", headers=headers).json()["data"]
    online = next(host for host in hosts if host["status"] == "online")
    isolated = client.post(f"/api/v1/hosts/{online['id']}/isolate", headers=headers)
    assert isolated.status_code == 200
    assert isolated.json()["data"]["status"] == "isolated"
    again = client.post(f"/api/v1/hosts/{online['id']}/isolate", headers=headers)
    assert again.status_code == 409
    scanned = client.post(f"/api/v1/hosts/{online['id']}/scan", headers=headers)
    assert scanned.json()["data"]["last_scan"]["findings"] in {0, 1}
    forensic = client.post(f"/api/v1/hosts/{online['id']}/forensics", headers=headers)
    note = forensic.json()["data"]["last_forensics"]
    assert note["files_collected"] == 0
    assert note["mode"] == "simulated"
    released = client.post(f"/api/v1/hosts/{online['id']}/release", headers=headers)
    assert released.json()["data"]["status"] == "online"
    offline = next(host for host in hosts if host["status"] == "offline")
    blocked = client.post(f"/api/v1/hosts/{offline['id']}/scan", headers=headers)
    assert blocked.status_code == 409


def test_incidents(client):
    headers = auth_header("analyst")
    created = client.post(
        "/api/v1/incidents",
        headers=headers,
        json={"title": "Lab case from the API", "severity": "low", "summary": "Opened by the test suite."},
    )
    assert created.status_code == 201
    incident = created.json()["data"]
    assert incident["status"] == "new"
    noted = client.post(
        f"/api/v1/incidents/{incident['id']}/notes",
        headers=headers,
        json={"body": "A note that stays inside the simulation."},
    )
    assert noted.status_code == 200
    assert noted.json()["data"]["note_count"] >= 1
    updated = client.patch(
        f"/api/v1/incidents/{incident['id']}",
        headers=headers,
        json={"status": "investigating"},
    )
    assert updated.json()["data"]["status"] == "investigating"
    denied = client.post(
        "/api/v1/incidents",
        headers=auth_header("viewer"),
        json={"title": "Viewer should not", "severity": "low", "summary": "Denied."},
    )
    assert denied.status_code == 403


def test_user_admin_and_key_rotation(client, settings):
    viewer = client.get("/api/v1/users", headers=auth_header("viewer"))
    assert viewer.status_code == 403
    created = client.post(
        "/api/v1/users",
        headers=auth_header("admin"),
        json={
            "username": "night-shift",
            "display_name": "Night shift",
            "password": "NightShift!24",
            "role": "analyst",
        },
    )
    assert created.status_code == 201
    new_user = created.json()["data"]
    assert new_user["api_key"].startswith("hk_demo_")
    assert "password" not in created.json()["data"]
    log = settings.telemetry_path.read_text(encoding="utf-8")
    assert "NightShift!24" not in log
    assert new_user["api_key"] not in log

    self_edit = client.patch(
        "/api/v1/users/1",
        headers=auth_header("admin"),
        json={"role": "viewer"},
    )
    assert self_edit.status_code == 409

    rotated = client.post(f"/api/v1/users/{new_user['id']}/rotate-key", headers=auth_header("admin"))
    assert rotated.status_code == 200
    fresh = rotated.json()["data"]["api_key"]
    assert fresh != new_user["api_key"]
    assert fresh not in settings.telemetry_path.read_text(encoding="utf-8")
    old = client.get("/api/v1/auth/me", headers={"X-API-Key": new_user["api_key"]})
    assert old.status_code == 401
    current = client.get("/api/v1/auth/me", headers={"X-API-Key": fresh})
    assert current.status_code == 200

    # The seeded admin is the only admin until we promote someone.
    promoted = client.patch(
        f"/api/v1/users/{new_user['id']}",
        headers=auth_header("admin"),
        json={"role": "admin"},
    )
    assert promoted.status_code == 200
    demoted = client.patch("/api/v1/users/1", headers={"X-API-Key": fresh}, json={"role": "viewer"})
    assert demoted.status_code == 200
    # Putting the original admin back keeps the demo usable inside this database.
    restored = client.patch(
        "/api/v1/users/1",
        headers={"X-API-Key": fresh},
        json={"role": "admin"},
    )
    assert restored.status_code == 200
    assert any(person.username == "admin" for person in DEMO_USERS)


def test_telemetry_filters_and_query_store_cap(tmp_path):
    from fastapi.testclient import TestClient

    from apparition.config import Settings
    from apparition.main import create_app

    settings = Settings.for_tests(tmp_path / "cap", telemetry_db_max_rows=5)
    app = create_app(settings)
    with TestClient(app) as test_client:
        rows = test_client.get("/api/v1/telemetry", headers=auth_header("admin"), params={"limit": 50})
        assert rows.status_code == 200
        body = rows.json()
        assert body["meta"]["total"] <= 5
        assert len(body["data"]) <= 5
        filtered = test_client.get(
            "/api/v1/telemetry",
            headers=auth_header("admin"),
            params={"actor": "analyst", "limit": 50},
        )
        assert all(event["actor"] == "analyst" for event in filtered.json()["data"])
    app.state.db.close()
    assert settings.telemetry_path.exists()
    lines = [line for line in settings.telemetry_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) >= 5


def test_search_does_not_match_everything(client):
    headers = auth_header("viewer")
    everything = client.get("/api/v1/alerts", headers=headers).json()["data"]
    narrow = client.get("/api/v1/alerts", headers=headers, params={"q": "%"}).json()["data"]
    assert len(narrow) < len(everything)
    injected = client.get("/api/v1/alerts", headers=headers, params={"q": "' OR 1=1 --"})
    assert injected.status_code == 200
    assert len(injected.json()["data"]) < len(everything)


def test_body_limit(client):
    response = client.post(
        "/api/v1/auth/login",
        content=b"{" + b"a" * 100_001,
        headers={"Content-Type": "application/json", "Content-Length": "100001"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"
