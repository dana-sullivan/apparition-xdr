from datetime import date
from decimal import Decimal
from pathlib import Path

from apparition.datalake import CATEGORY_SIZE, TIER_COST, hour_weights, overage_gb, query_cost, resolve_detail, share_for, write_datalake
from apparition.usage import UsageStore
from tests.conftest import auth_header


def test_overage_and_source_shares():
    assert overage_gb(Decimal("12"), Decimal("5")) == Decimal("7")
    assert overage_gb(Decimal("3"), Decimal("5")) == Decimal("0")
    assert query_cost(Decimal("1000"), Decimal("0.005")) == Decimal("5.00")
    assert TIER_COST["archive"] > TIER_COST["cold"] > TIER_COST["hot"]
    assert CATEGORY_SIZE["network_conn"] > CATEGORY_SIZE["process"] > CATEGORY_SIZE["heartbeat"]
    assert share_for("Banking", "identity") > share_for("University", "identity")
    assert share_for("Technology", "cloud") > share_for("Legal", "cloud")
    assert share_for("Hospital", "endpoint") == Decimal(1)
    weekday = hour_weights("Legal", "laptop", True)
    weekend = hour_weights("Legal", "laptop", False)
    assert abs(sum(weekday) - Decimal(1)) < Decimal("0.0000001")
    assert weekday[10] / weekday[3] > weekend[10] / weekend[3]
    assert resolve_detail("device", 5_000_000, 800_000) == "class"
    assert resolve_detail("class", 5_000_000, 800_000) == "class"
    sql = Path(__file__).resolve().parents[1].joinpath("schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE datalake_daily_ingest" in sql
    assert "CREATE TABLE datalake_queries" in sql
    assert "AS datalake_cost" in sql
    assert "gb_per_active_device" in sql


def test_endpoint_bytes_match_and_retention_addon_applies(tmp_path):
    store = UsageStore(tmp_path)
    with store.connect() as conn:
        conn.execute(
            """
            INSERT INTO customers (
                customer_id, name, industry, plan, region, country, city, employee_count, description,
                device_count, signup_date, status, churned_date
            ) VALUES (
                'blackbriar', 'Blackbriar University', 'University', 'business', 'us-northeast',
                'United States', 'Burlington', 10, 'Test', 1, '2026-01-01', 'active', NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO contracts (
                contract_id, contract_type, seller, buyer, start_date, end_date, term_months, auto_renew,
                status, licensed_seats, price_per_seat_per_month, list_price, discount_pct, billing_frequency,
                payment_terms, currency, total_contract_value, annual_recurring_revenue, overage_policy, plan, description
            ) VALUES (
                'ctr-bb', 'direct', 'apparition', 'blackbriar', '2026-01-01', '2027-01-01', 12, 1,
                'active', 100, '10.00', '14.00', '0.00', 'annual_upfront', 'net_30', 'USD',
                '12000.00', '12000.00', 'true_up', 'business', 'Test'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO devices (
                device_id, customer_id, hostname, os, form_factor, sensor_version, status,
                enrolled_at, decommissioned_at, first_seen, last_seen
            ) VALUES (
                'blackbriar-1', 'blackbriar', 'bb-win', 'Windows 11', 'laptop', '1.6.2', 'enrolled',
                '2026-01-01', NULL, '2026-01-01', NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO device_daily_uploads (
                upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
            ) VALUES ('2026-11-18', '2026-11-18T12:00:00Z', 'blackbriar', 'blackbriar-1', 1000000000, 1000, '1.6.2')
            """
        )
        write_datalake(conn, date(2026, 11, 18), date(2026, 11, 18))
        endpoint = conn.execute(
            """
            SELECT gb_ingested, events FROM datalake_daily_ingest
            WHERE customer_id = 'blackbriar' AND source_type = 'endpoint'
            """
        ).fetchone()
        grant = conn.execute("SELECT * FROM datalake_entitlements WHERE customer_id = 'blackbriar'").fetchone()
        stored = conn.execute("SELECT * FROM datalake_storage_daily WHERE customer_id = 'blackbriar'").fetchone()
        rolled = conn.execute(
            """
            SELECT SUM(CAST(gb AS REAL)) AS gb, COUNT(*) AS n
            FROM datalake_transfers
            WHERE customer_id = 'blackbriar' AND direction = 'ingest' AND source_type = 'endpoint'
            """
        ).fetchone()
        manifest = conn.execute("SELECT grain, detail, note FROM datalake_manifest").fetchone()
        columns = {row[1] for row in conn.execute("PRAGMA table_info(datalake_transfers)")}
        activities = {
            row[0]
            for row in conn.execute(
                "SELECT DISTINCT activity FROM datalake_transfers WHERE customer_id = 'blackbriar' AND direction = 'egress'"
            )
        }
        heartbeat = conn.execute(
            """
            SELECT SUM(CAST(gb AS REAL)) AS gb FROM datalake_transfers
            WHERE customer_id = 'blackbriar' AND data_category = 'heartbeat'
            """
        ).fetchone()
        heavy = conn.execute(
            """
            SELECT SUM(CAST(gb AS REAL)) AS gb FROM datalake_transfers
            WHERE customer_id = 'blackbriar' AND source_type = 'endpoint' AND data_category IN ('process', 'network_conn')
            """
        ).fetchone()
        sample = conn.execute(
            """
            SELECT device_type, sensor_version, compression, ingest_region, retention_tier, upload_type
            FROM datalake_transfers
            WHERE customer_id = 'blackbriar' AND source_type = 'endpoint' AND data_category != 'heartbeat'
            LIMIT 1
            """
        ).fetchone()
        cold = conn.execute(
            """
            SELECT storage_tier, time_range_bucket, request_type FROM datalake_transfers
            WHERE customer_id = 'blackbriar' AND direction = 'egress' AND storage_tier IN ('cold', 'archive')
            """
        ).fetchone()
    assert Decimal(endpoint["gb_ingested"]) == Decimal("1.000000")
    assert int(endpoint["events"]) == 1000
    assert int(grant["base_retention_days"]) == 90
    assert int(grant["retention_days"]) == 180
    assert int(grant["hot_days"]) == 30
    assert Decimal(grant["addon_usd_per_seat_month"]) == Decimal("1.50")
    assert Decimal(stored["gb_ingested"]) > Decimal("1")
    assert abs(Decimal(stored["gb_stored"]) - (Decimal(stored["gb_hot"]) + Decimal(stored["gb_cold"]))) <= Decimal("0.000002")
    assert abs(Decimal(str(rolled["gb"])) - Decimal(1)) < Decimal("0.0001")
    assert int(rolled["n"]) >= 24
    assert manifest["grain"] == "hourly"
    assert manifest["detail"] == "class"
    assert "Metadata only" in manifest["note"]
    assert columns.isdisjoint({"payload", "body", "raw_event", "event_json"})
    assert Decimal(str(heartbeat["gb"])) < Decimal(str(heavy["gb"]))
    assert sample["device_type"] in {"laptop", "workstation", "mobile"}
    assert sample["sensor_version"] == "1.6.2"
    assert sample["compression"] == "zstd"
    assert sample["ingest_region"] == "us-east"
    assert sample["retention_tier"] == "180d"
    assert sample["upload_type"] in {"realtime_stream", "batch", "backfill", "retry"}
    assert cold["request_type"] == "report"
    assert cold["storage_tier"] == "cold"
    assert cold["time_range_bucket"] == "30d"
    assert {"search", "report", "api"} <= activities


def test_search_is_telemetry_and_hunt_is_gated(client, settings):
    store = UsageStore(settings.data_dir)
    with store.connect() as conn:
        conn.execute(
            """
            INSERT INTO customers (
                customer_id, name, industry, plan, region, country, city, employee_count, description,
                device_count, signup_date, status, churned_date
            ) VALUES (
                'pemberwick', 'Pemberwick Savings Bank', 'Banking', 'business', 'us-northeast',
                'United States', 'Portsmouth', 10, 'Test', 1, '2026-01-01', 'active', NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO customers (
                customer_id, name, industry, plan, region, country, city, employee_count, description,
                device_count, signup_date, status, churned_date
            ) VALUES (
                'hartmoor', 'Hartmoor Energy', 'Energy', 'enterprise', 'us-south',
                'United States', 'Oklahoma City', 10, 'Test', 1, '2026-01-01', 'active', NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO msps (
                msp_id, name, msp_type, region, country, city, employee_count, services, partner_tier, signup_date, description
            ) VALUES (
                'hearthstone', 'Hearthstone Regional IT', 'MSP', 'us-northeast', 'United States', 'Portland',
                85, 'Managed detection and response', 'select', '2024-01-01', 'Test'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO customer_msp_relationships (
                customer_id, msp_id, relationship_type, start_date, end_date, billing
            ) VALUES ('pemberwick', 'hearthstone', 'fully_managed', '2026-01-01', NULL, 'through_msp')
            """
        )
    searched = client.post(
        "/api/v1/datalake/pemberwick/search",
        headers=auth_header("viewer"),
        json={"query": "script host with an outbound connection"},
    )
    assert searched.status_code == 200
    assert searched.json()["data"]["query_type"] == "search"
    events = client.get(
        "/api/v1/telemetry",
        headers=auth_header("admin"),
        params={"action": "datalake.search", "limit": 5},
    )
    assert events.status_code == 200
    assert events.json()["data"]
    denied = client.post(
        "/api/v1/datalake/pemberwick/hunt",
        headers=auth_header("viewer"),
        json={"query": "rare signed binary"},
    )
    assert denied.status_code == 403
    hunted = client.post(
        "/api/v1/datalake/pemberwick/hunt",
        headers=auth_header("analyst"),
        json={"query": "rare signed binary"},
    )
    assert hunted.status_code == 200
    assert hunted.json()["data"]["query_type"] == "hunt"
    from apparition.personas import PERSONAS
    owen = next(person for person in PERSONAS if person.username == "msp-owen")
    outside = client.post(
        "/api/v1/datalake/hartmoor/search",
        headers={"X-API-Key": owen.api_key},
        json={"query": "outside the book"},
    )
    assert outside.status_code == 403
