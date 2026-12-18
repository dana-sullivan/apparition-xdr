from datetime import date
from pathlib import Path

from apparition.personas import PERSONAS
from apparition.usage import CUSTOMER_CATALOG, UsageStore, backfill, build_relationships
from tests.conftest import auth_header

END = date(2026, 11, 24)


def test_relationships_switch_and_end():
    rows = build_relationships(CUSTOMER_CATALOG, END)
    by_customer = {}
    for customer_id, msp_id, relationship_type, start, end, billing in rows:
        by_customer.setdefault(customer_id, []).append((start, end, msp_id, relationship_type, billing))

    kestrel = by_customer["kestrel-holm"]
    assert [item[2] for item in kestrel] == ["copperline", "hearthstone"]
    assert kestrel[0][3] == "resale_only"
    assert kestrel[0][1] == kestrel[1][0]
    assert kestrel[1][1] is None

    calder = by_customer["calder-county"]
    assert [item[2] for item in calder] == ["harbourline", "hearthstone"]
    assert calder[-1][1] is not None
    assert calder[-1][1] < END.isoformat()

    assert by_customer["hartmoor"][0][1] is not None
    assert by_customer["lakeshore"][0][2:] == ("northwatch", "after_hours", "direct")
    assert by_customer["kinabalu"][0][2] == "lantern"
    assert "glassfinch" not in by_customer
    assert "blackbriar" not in by_customer
    sql = Path(__file__).resolve().parents[1].joinpath("schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE msps" in sql
    assert "CREATE TABLE customer_msp_relationships" in sql
    assert "r.msp_id = 'hearthstone'" in sql


def test_dad_groups_by_msp_and_direct(tmp_path):
    store = UsageStore(tmp_path)
    backfill(store, days=30, customer_count=16, device_scale=0.02, target_mb=0, end=END)
    day = "2026-11-24"
    hearth = store.active_customer_ids("hearthstone", day)
    assert "pemberwick" in hearth
    assert "northwharf" in hearth
    assert "kestrel-holm" in hearth
    assert "calder-county" not in hearth
    assert "hartmoor" not in store.active_customer_ids("northwatch", day)
    assert "lakeshore" in store.active_customer_ids("northwatch", day)
    def count(**kwargs) -> int:
        rows = store.active_devices("day", day, day, **kwargs)
        return rows[0]["active_devices"] if rows else 0

    overall = count()
    assert count(coverage="msp") + count(coverage="direct") == overall
    assert overall > 0
    assert count(msp_id="hearthstone") == sum(count(customer_id=customer_id) for customer_id in hearth)


def test_msp_analyst_is_limited_to_their_book(client, settings):
    backfill(UsageStore(settings.data_dir), days=10, customer_count=16, device_scale=0.01, target_mb=0, end=END)
    owen = next(person for person in PERSONAS if person.username == "msp-owen")
    ada = next(person for person in PERSONAS if person.username == "msp-ada")
    headers = {"X-API-Key": owen.api_key}
    book = client.get("/api/v1/customers", headers=headers)
    assert book.status_code == 200
    names = {row["customer_id"] for row in book.json()["data"]}
    assert "pemberwick" in names
    assert "hartmoor" not in names
    allowed = client.get("/api/v1/customers/pemberwick", headers=headers)
    assert allowed.status_code == 200
    denied = client.get("/api/v1/customers/hartmoor", headers=headers)
    assert denied.status_code == 403
    events = client.get(
        "/api/v1/telemetry",
        headers=auth_header("admin"),
        params={"actor": "msp-owen", "action": "permission.denied", "limit": 10},
    ).json()["data"]
    assert events
    assert events[0]["details"]["msp_id"] == "hearthstone"
    assert events[0]["details"]["customer_id"] == "hartmoor"
    ada_book = client.get("/api/v1/customers", headers={"X-API-Key": ada.api_key})
    ada_names = {row["customer_id"] for row in ada_book.json()["data"]}
    assert "lakeshore" in ada_names
    assert "redkettle" in ada_names
    assert "pemberwick" not in ada_names
    scoped = client.get(
        "/api/v1/usage/daily",
        headers=headers,
        params={"start": "2026-11-20", "end": "2026-11-24", "msp_id": "hearthstone"},
    )
    assert scoped.status_code == 200
    assert scoped.json()["data"]["msp_id"] == "hearthstone"
    other = client.get("/api/v1/usage/daily", headers=headers, params={"msp_id": "lantern"})
    assert other.status_code == 403
