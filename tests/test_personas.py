from apparition.permissions import has_capability
from apparition.personas import PERSONAS
from apparition.telemetry import client_ip
from tests.conftest import auth_header


class _Client:
    def __init__(self, host):
        self.host = host


class _Request:
    def __init__(self, host, hinted):
        self.client = _Client(host)
        self.headers = {"x-apparition-client-ip": hinted}


def test_personas_are_seeded(client):
    rows = client.get("/api/v1/people", headers=auth_header("viewer")).json()["data"]
    by_name = {row["username"]: row for row in rows}
    assert len(PERSONAS) >= 10
    for person in PERSONAS:
        assert person.username in by_name
        row = by_name[person.username]
        assert row["email"] == person.email
        assert row["role"] == person.role
        assert row["display_name"] == person.display_name
        assert "api_key" not in row


def test_tier1_can_acknowledge_but_not_isolate(client):
    headers = {"X-API-Key": next(p.api_key for p in PERSONAS if p.username == "t1-maya")}
    listing = client.get("/api/v1/alerts", headers=headers, params={"status": "open"})
    alert_id = listing.json()["data"][0]["id"]
    acknowledged = client.post(f"/api/v1/alerts/{alert_id}/acknowledge", headers=headers)
    assert acknowledged.status_code == 200
    hosts = client.get("/api/v1/hosts", headers=headers).json()["data"]
    online = next(host for host in hosts if host["status"] == "online")
    denied = client.post(f"/api/v1/hosts/{online['id']}/isolate", headers=headers)
    assert denied.status_code == 403
    events = client.get(
        "/api/v1/telemetry",
        headers=auth_header("admin"),
        params={"actor": "t1-maya", "action": "permission.denied", "limit": 20},
    ).json()["data"]
    assert any(event["result"] == "denied" and event["details"]["required_capability"] == "host.contain" for event in events)


def test_read_only_roles_are_denied_mutations(client):
    for username in ("audit-casey", "exec-morgan", "mssp-riley"):
        person = next(item for item in PERSONAS if item.username == username)
        assert not has_capability(person.role, "alert.acknowledge")
        response = client.post("/api/v1/alerts/1/acknowledge", headers={"X-API-Key": person.api_key})
        assert response.status_code == 403
    executive = next(item for item in PERSONAS if item.username == "exec-morgan")
    hidden = client.get("/api/v1/users", headers={"X-API-Key": executive.api_key})
    assert hidden.status_code == 403
    robin = next(item for item in PERSONAS if item.username == "plat-robin")
    visible = client.get("/api/v1/users", headers={"X-API-Key": robin.api_key})
    assert visible.status_code == 200
    assert any(row["username"] == "t1-maya" and row["api_key"].startswith("hk_demo_") for row in visible.json()["data"])


def test_login_updates_last_login_and_history(client):
    person = next(item for item in PERSONAS if item.username == "det-grace")
    failed = client.post("/api/v1/auth/login", json={"username": person.username, "password": "nope"})
    assert failed.status_code == 401
    signed = client.post("/api/v1/auth/login", json={"username": person.username, "password": person.password})
    assert signed.status_code == 200
    people = client.get("/api/v1/people", headers={"Authorization": f"Bearer {signed.json()['data']['token']}"})
    row = next(item for item in people.json()["data"] if item["username"] == "det-grace")
    assert row["last_login_at"]
    assert row["login_count"] >= 1
    history = client.get("/api/v1/people/det-grace/logins", headers=auth_header("admin"))
    results = {event["result"] for event in history.json()["data"]}
    assert "success" in results
    assert "failure" in results


def test_simulated_client_ip_only_from_loopback():
    assert client_ip(_Request("127.0.0.1", "10.24.8.21")) == "10.24.8.21"
    assert client_ip(_Request("localhost", "10.24.8.22")) == "10.24.8.22"
    assert client_ip(_Request("10.1.1.1", "10.24.8.21")) == "10.1.1.1"
    assert client_ip(_Request("127.0.0.1", "not-an-ip")) == "127.0.0.1"


def test_readme_lists_persona_passwords():
    from pathlib import Path

    readme = Path(__file__).resolve().parents[1].joinpath("README.md").read_text(encoding="utf-8")
    for person in PERSONAS:
        assert person.username in readme
        assert person.password in readme
        assert person.email in readme
