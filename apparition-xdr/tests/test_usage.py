from datetime import date
from pathlib import Path

import pytest

from apparition.usage import UsageStore, backfill, checkin_probability
from tests.conftest import auth_header

END = date(2026, 11, 24)


def test_dad_counts_a_device_once_per_day(tmp_path):
    store = UsageStore(tmp_path)
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO customers (customer_id, name, industry, plan, region, device_count, signup_date, status, churned_date) VALUES ('c1','C','finance','business','us-east',2,'2026-01-01','active',NULL)"
        )
        conn.executemany(
            """
            INSERT INTO device_daily_uploads (
                upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
            ) VALUES (?, ?, 'c1', ?, 100, 1, '1.6.2')
            """,
            [
                ("2026-11-01", "2026-11-01T10:00:00Z", "dev-a"),
                ("2026-11-01", "2026-11-01T16:00:00Z", "dev-a"),
                ("2026-11-01", "2026-11-01T11:00:00Z", "dev-b"),
                ("2026-11-02", "2026-11-02T11:00:00Z", "dev-a"),
            ],
        )
    daily = store.active_devices("day", "2026-11-01", "2026-11-02", None)
    assert daily == [
        {"period": "2026-11-01", "active_devices": 2},
        {"period": "2026-11-02", "active_devices": 1},
    ]
    only_b = store.active_devices("day", "2026-11-01", "2026-11-02", "c1")
    assert only_b[0]["active_devices"] == 2
    weekly = store.active_devices("week", "2026-11-01", "2026-11-02", None)
    assert weekly
    assert all(row["period"] and row["active_devices"] >= 1 for row in weekly)
    assert sum(row["active_devices"] for row in weekly) >= 2
    monthly = store.active_devices("month", "2026-11-01", "2026-11-02", None)
    assert monthly == [{"period": "2026-11", "active_devices": 2}]


def test_backfill_churn_signup_and_dad_adds_up(tmp_path):
    store = UsageStore(tmp_path)
    info = backfill(
        store,
        days=21,
        customer_count=16,
        device_scale=0.02,
        target_mb=0,
        end=END,
    )
    assert info["customers"] == 16
    assert info["devices"] > 0
    start = "2026-11-04"
    end = "2026-11-24"
    overall = {row["period"]: row["active_devices"] for row in store.active_devices("day", start, end, None)}
    customers = store.list_customers()
    summed = {day: 0 for day in overall}
    for customer in customers:
        for row in store.active_devices("day", start, end, customer["customer_id"]):
            summed[row["period"]] += row["active_devices"]
    assert summed == overall
    hearth = store.active_devices("day", start, end, "hearth-twine")
    pinon = store.active_devices("day", start, end, "pinon-health")
    assert hearth == []
    assert pinon == []
    glassfinch = store.active_devices("day", "2026-10-01", "2026-10-20", "glassfinch")
    assert glassfinch == []
    recent_glassfinch = store.active_devices("day", "2026-11-20", "2026-11-24", "glassfinch")
    assert sum(row["active_devices"] for row in recent_glassfinch) > 0
    pemberwick = next(row for row in customers if row["customer_id"] == "pemberwick")
    assert pemberwick["city"] == "Portsmouth"
    assert pemberwick["country"] == "United States"
    assert "community bank" in pemberwick["description"]
    lakeshore = next(row for row in customers if row["customer_id"] == "lakeshore")
    bank_ratio = pemberwick["device_count"] / pemberwick["employee_count"]
    hospital_ratio = lakeshore["device_count"] / lakeshore["employee_count"]
    assert bank_ratio > hospital_ratio
    uploads = list((tmp_path / "device_uploads").glob("*.jsonl"))
    assert uploads
    assert "sensor_version" in uploads[0].read_text(encoding="utf-8").splitlines()[0]


def test_usage_api_and_schema_file(client, settings):
    backfill(
        UsageStore(settings.data_dir),
        days=8,
        customer_count=2,
        device_scale=0.01,
        target_mb=0,
        end=END,
    )
    headers = auth_header("viewer")
    daily = client.get(
        "/api/v1/usage/daily",
        headers=headers,
        params={"start": "2026-11-20", "end": "2026-11-24"},
    )
    assert daily.status_code == 200
    body = daily.json()["data"]
    assert body["metric"] == "daily_active_devices"
    assert "uploaded sensor data" in body["definition"]
    assert body["series"]
    missing = client.get("/api/v1/usage/daily", headers=headers, params={"customer_id": "missing"})
    assert missing.status_code == 404
    customers = client.get("/api/v1/customers", headers=headers)
    assert customers.status_code == 200
    assert customers.json()["data"][0]["industry"]
    devices = client.get("/api/v1/customers/pemberwick/devices", headers=headers)
    assert devices.status_code == 200
    assert devices.json()["meta"]["total"] >= 1
    spec = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/usage/daily" in spec
    assert "/api/v1/usage/weekly" in spec
    assert "/api/v1/usage/monthly" in spec
    sql = Path(__file__).resolve().parents[1].joinpath("schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE device_daily_uploads" in sql
    assert "COUNT(DISTINCT device_id)" in sql


def test_personalities_change_the_chance_of_a_checkin():
    saturday = date(2026, 11, 21)
    assert checkin_probability("office_hours", "laptop", saturday) < 0.2
    assert checkin_probability("always_on", "laptop", saturday) > 0.7
    assert checkin_probability("branch_hours", "laptop", saturday) < 0.25
    labor_day = date(2026, 9, 7)
    ordinary_monday = date(2026, 9, 14)
    assert checkin_probability("civic_hours", "laptop", labor_day) < checkin_probability(
        "civic_hours", "laptop", ordinary_monday
    )
    summer = date(2026, 7, 15)
    term = date(2026, 10, 14)
    assert checkin_probability("academic_us", "laptop", summer) < checkin_probability("academic_us", "laptop", term)
    assert checkin_probability("academic_uk", "laptop", date(2026, 8, 10)) < checkin_probability(
        "academic_uk", "laptop", date(2026, 10, 12)
    )
    peak = date(2026, 11, 20)
    quiet = date(2026, 10, 16)
    assert checkin_probability("retail_calendar", "laptop", peak) > checkin_probability("retail_calendar", "laptop", quiet)
    assert checkin_probability("always_on", "server", saturday) > 0.95
    german_holiday = date(2026, 10, 3)
    assert checkin_probability("plant_de", "laptop", german_holiday) < checkin_probability(
        "plant_de", "laptop", date(2026, 10, 5)
    )


def test_target_size_is_capped(tmp_path):
    with pytest.raises(ValueError, match="10240"):
        backfill(
            UsageStore(tmp_path),
            days=1,
            customer_count=1,
            device_scale=0.01,
            target_mb=20000,
            end=END,
        )
