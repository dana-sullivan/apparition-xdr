#!/usr/bin/env python3
"""Generate a Apparition usage extract and bulk-load it into Postgres.

The loader calls the simulator (``apparition.usage.backfill``), then COPY-loads
the SQLite tables into schema ``apparition_raw``. Connection settings come from
the environment. The password is never printed.

Default extract: 16 customers, 6 MSPs, full fleet, 240 days, hourly lake
metering. That is sized for roughly 600–900 MB once
``dana-sullivan/xdr-analytics`` has built the marts, under the 1024 MB cap.
``--bigger`` asks for 365 days and still will not load a database that
projects over the cap.

The cap covers raw tables (heap, indexes, TOAST) plus an allowance for the
tables built by ``dana-sullivan/xdr-analytics``. Views are treated as free.
If the projection is over the cap the loader first rolls lake transfers up
to the day, then shortens history, and refuses to load if it still does not
fit.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from apparition.contracts import USD_PER_CURRENCY  # noqa: E402
from apparition.datalake import write_datalake  # noqa: E402
from apparition.economics import load_assumptions, write_economics  # noqa: E402
from apparition.usage import UsageStore, backfill  # noqa: E402

DEFAULT_DAYS = 240
DEFAULT_CAP_MB = 1024
RAW_SCHEMA = "apparition_raw"
SAMPLE_SCHEMA = "apparition_raw_estimate"
SAMPLE_ROWS = 20000

# Secondary indexes copied from schema.sql. Primary keys are declared on the
# tables. The size sample creates the same indexes so the projection includes
# them. pg_total_relation_size counts heap, toast, and indexes.


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, "")
    if value.strip():
        return value.strip()
    if default is None:
        raise SystemExit(f"missing environment variable {name}")
    return default


def connection_kwargs() -> dict:
    return {
        "host": _env("PGHOST"),
        "port": int(_env("PGPORT", "25060")),
        "user": _env("PGUSER"),
        "password": _env("PGPASSWORD"),
        "dbname": _env("PGDATABASE", "defaultdb"),
        "sslmode": _env("PGSSLMODE", "require"),
        "application_name": "apparition_loader",
        "connect_timeout": 15,
    }


def redact(exc: BaseException) -> str:
    text = str(exc)
    password = os.environ.get("PGPASSWORD", "")
    if password:
        text = text.replace(password, "***")
    return text


def connect():
    kwargs = connection_kwargs()
    print(
        "connecting "
        f"host={kwargs['host']} port={kwargs['port']} dbname={kwargs['dbname']} "
        f"user={kwargs['user']} sslmode={kwargs['sslmode']}"
    )
    try:
        conn = psycopg.connect(**kwargs)
    except psycopg.Error as exc:
        raise SystemExit(f"postgres connection failed: {redact(exc)}") from None
    conn.autocommit = True
    return conn


def patch_lake_grain(grain: str):
    """Point the simulator's lake writer at hourly or daily buckets.

    ``write_datalake`` reads grain from the assumptions object it imports.
    Replacing that binding avoids editing ``config/unit_economics.toml``.
    """
    import apparition.datalake as datalake

    original = datalake.load_assumptions

    def patched(path=None):
        assumptions = original(path)
        return replace(assumptions, lake_grain=grain, lake_detail="class")

    datalake.load_assumptions = patched
    return original


def rate_rows() -> list[tuple]:
    """Unit prices, FX, and scan-tier multiples.

    ``dana-sullivan/xdr-analytics`` pivots this table. This repository only
    loads the rows.
    """
    rates = load_assumptions()
    notes = {
        "ingest_usd_per_gb": (rates.ingest_usd_per_gb, "USD per GB", "Parsed telemetry ingest. CloudWatch Logs public price is the anchor."),
        "hot_storage_usd_per_gb_month": (rates.hot_storage_usd_per_gb_month, "USD per GB-month", "Indexed hot retention. Higher than S3 Standard because the bytes are searchable."),
        "cold_storage_usd_per_gb_month": (rates.cold_storage_usd_per_gb_month, "USD per GB-month", "Cold retention, near S3 Standard-IA."),
        "compute_usd_per_million_events": (rates.compute_usd_per_million_events, "USD per million events", "Parse plus a cheap detection pass."),
        "support_monthly": (rates.support_monthly, "USD per month", "Fixed support pool. Split 40 percent by tenant and 60 percent by active devices."),
        "soc_tooling_monthly": (rates.soc_tooling_monthly, "USD per month", "Fixed SOC tooling pool, allocated by active devices."),
        "threat_intel_monthly": (rates.threat_intel_monthly, "USD per month", "Fixed threat-intel pool, split across tenants that uploaded that day."),
        "support_by_customer": (rates.support_by_customer, "share", "Portion of the support pool split equally across active tenants."),
        "support_by_device": (rates.support_by_device, "share", "Portion of the support pool split by active devices."),
        "soc_tooling_by_device": (Decimal(1), "share", "SOC tooling follows active devices."),
        "threat_intel_by_customer": (Decimal(1), "share", "Threat intel is split equally across tenants that uploaded."),
        "query_usd_per_gb": (rates.query_usd_per_gb, "USD per GB scanned", "Base scan price before the storage-tier multiple. Athena is $5 per TB."),
        "egress_usd_per_gb": (rates.egress_usd_per_gb, "USD per GB", "Data transfer out. The app folds this into compute; the mart keeps it as its own component."),
        "overage_usd_per_gb": (rates.overage_usd_per_gb, "USD per GB", "Ingest overage price charged to the customer. It is revenue, not COGS."),
        "query_tier_hot": (Decimal(1), "multiplier", "Scan multiple for the hot tier."),
        "query_tier_warm": (Decimal("1.5"), "multiplier", "Scan multiple for the warm tier."),
        "query_tier_cold": (Decimal("2.5"), "multiplier", "Scan multiple for the cold tier."),
        "query_tier_archive": (Decimal(4), "multiplier", "Scan multiple for the archive tier."),
        "year_days": (Decimal(365), "days", "Recognized subscription revenue divides Apparition ARR by 365."),
    }
    rows = []
    for key, (value, unit, note) in notes.items():
        rows.append((key, str(value), unit, note))
    for currency, rate in sorted(USD_PER_CURRENCY.items()):
        rows.append((f"fx_{currency.lower()}", str(rate), "USD per 1 unit", f"Demo FX used by the Apparition app for {currency}."))
    return rows


# Explicit column lists keep COPY independent of SQLite's physical order.
TABLES: list[dict] = [
    {
        "name": "customers",
        "select": """
            SELECT customer_id, name, industry, region, country, city, employee_count, plan,
                   signup_date, status, churned_date, description, device_count
            FROM customers ORDER BY customer_id
        """,
        "ddl": """
            customer_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            industry TEXT NOT NULL,
            region TEXT NOT NULL,
            country TEXT NOT NULL,
            city TEXT NOT NULL,
            employee_count INTEGER NOT NULL,
            plan TEXT NOT NULL,
            signup_date DATE NOT NULL,
            status TEXT NOT NULL,
            churned_date DATE,
            description TEXT NOT NULL,
            device_count INTEGER NOT NULL
        """,
        "indexes": [],
    },
    {
        "name": "devices",
        "select": """
            SELECT device_id, customer_id, hostname, os, form_factor, sensor_version, status,
                   enrolled_at, decommissioned_at, first_seen, last_seen
            FROM devices ORDER BY device_id
        """,
        "ddl": """
            device_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            hostname TEXT NOT NULL,
            os TEXT NOT NULL,
            form_factor TEXT NOT NULL,
            sensor_version TEXT NOT NULL,
            status TEXT NOT NULL,
            enrolled_at DATE NOT NULL,
            decommissioned_at DATE,
            first_seen DATE NOT NULL,
            last_seen TIMESTAMPTZ
        """,
        "indexes": ["CREATE INDEX {s}_{n}_customer ON {q} (customer_id)"],
    },
    {
        "name": "msps",
        "select": """
            SELECT msp_id, name, msp_type, region, country, city, employee_count, services,
                   partner_tier, signup_date, description
            FROM msps ORDER BY msp_id
        """,
        "ddl": """
            msp_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            msp_type TEXT NOT NULL,
            region TEXT NOT NULL,
            country TEXT NOT NULL,
            city TEXT NOT NULL,
            employee_count INTEGER NOT NULL,
            services TEXT NOT NULL,
            partner_tier TEXT NOT NULL,
            signup_date DATE NOT NULL,
            description TEXT NOT NULL
        """,
        "indexes": [],
    },
    {
        "name": "customer_msp_relationships",
        "select": """
            SELECT relationship_id, customer_id, msp_id, relationship_type, start_date, end_date, billing
            FROM customer_msp_relationships ORDER BY relationship_id
        """,
        "ddl": """
            relationship_id INTEGER PRIMARY KEY,
            customer_id TEXT NOT NULL,
            msp_id TEXT NOT NULL,
            relationship_type TEXT NOT NULL,
            start_date DATE NOT NULL,
            end_date DATE,
            billing TEXT NOT NULL
        """,
        "indexes": [
            "CREATE INDEX {s}_{n}_customer ON {q} (customer_id, start_date)",
            "CREATE INDEX {s}_{n}_msp ON {q} (msp_id, start_date)",
        ],
    },
    {
        "name": "contracts",
        "select": """
            SELECT contract_id, contract_type, seller, buyer, start_date, end_date, term_months,
                   CASE WHEN auto_renew IN (1, '1', 't', 'true') THEN 1 ELSE 0 END AS auto_renew,
                   status, licensed_seats, price_per_seat_per_month, list_price, discount_pct,
                   billing_frequency, payment_terms, currency, total_contract_value,
                   annual_recurring_revenue, overage_policy, plan, description
            FROM contracts ORDER BY contract_id
        """,
        "ddl": """
            contract_id TEXT PRIMARY KEY,
            contract_type TEXT NOT NULL,
            seller TEXT NOT NULL,
            buyer TEXT NOT NULL,
            start_date DATE NOT NULL,
            end_date DATE,
            term_months INTEGER NOT NULL,
            auto_renew BOOLEAN NOT NULL,
            status TEXT NOT NULL,
            licensed_seats INTEGER NOT NULL,
            price_per_seat_per_month NUMERIC(12, 2) NOT NULL,
            list_price NUMERIC(12, 2) NOT NULL,
            discount_pct NUMERIC(6, 2) NOT NULL,
            billing_frequency TEXT NOT NULL,
            payment_terms TEXT NOT NULL,
            currency TEXT NOT NULL,
            total_contract_value NUMERIC(14, 2) NOT NULL,
            annual_recurring_revenue NUMERIC(14, 2) NOT NULL,
            overage_policy TEXT NOT NULL,
            plan TEXT NOT NULL,
            description TEXT NOT NULL
        """,
        "indexes": [
            "CREATE INDEX {s}_{n}_buyer ON {q} (buyer, status)",
            "CREATE INDEX {s}_{n}_seller ON {q} (seller, status)",
            "CREATE INDEX {s}_{n}_type ON {q} (contract_type, status)",
        ],
        "bools": {"auto_renew"},
    },
    {
        "name": "contract_seat_changes",
        "select": """
            SELECT change_id, contract_id, effective_date, seats_before, seats_after, reason
            FROM contract_seat_changes ORDER BY effective_date, change_id
        """,
        "ddl": """
            change_id TEXT PRIMARY KEY,
            contract_id TEXT NOT NULL,
            effective_date DATE NOT NULL,
            seats_before INTEGER NOT NULL,
            seats_after INTEGER NOT NULL,
            reason TEXT NOT NULL
        """,
        "indexes": ["CREATE INDEX {s}_{n}_contract ON {q} (contract_id, effective_date)"],
    },
    {
        "name": "invoices",
        "select": """
            SELECT invoice_id, contract_id, invoice_date, due_date, amount, currency, paid_date, status
            FROM invoices ORDER BY invoice_date, invoice_id
        """,
        "ddl": """
            invoice_id TEXT PRIMARY KEY,
            contract_id TEXT NOT NULL,
            invoice_date DATE NOT NULL,
            due_date DATE NOT NULL,
            amount NUMERIC(14, 2) NOT NULL,
            currency TEXT NOT NULL,
            paid_date DATE,
            status TEXT NOT NULL
        """,
        "indexes": ["CREATE INDEX {s}_{n}_status ON {q} (status, due_date)"],
    },
    {
        "name": "payments",
        "select": """
            SELECT payment_id, invoice_id, payment_date, amount, currency
            FROM payments ORDER BY payment_date, payment_id
        """,
        "ddl": """
            payment_id TEXT PRIMARY KEY,
            invoice_id TEXT NOT NULL,
            payment_date DATE NOT NULL,
            amount NUMERIC(14, 2) NOT NULL,
            currency TEXT NOT NULL
        """,
        "indexes": [],
    },
    {
        "name": "device_daily_uploads",
        "select": """
            SELECT upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
            FROM device_daily_uploads ORDER BY upload_date, device_id
        """,
        "ddl": """
            upload_date DATE NOT NULL,
            uploaded_at TIMESTAMPTZ NOT NULL,
            customer_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            bytes_uploaded BIGINT NOT NULL,
            event_count BIGINT NOT NULL,
            sensor_version TEXT NOT NULL
        """,
        "indexes": [
            "CREATE INDEX {s}_{n}_day_customer ON {q} (upload_date, customer_id)",
            "CREATE INDEX {s}_{n}_device_day ON {q} (device_id, upload_date)",
        ],
    },
    {
        "name": "cost_assumptions",
        "select": "SELECT assumption_key, value, unit, note FROM cost_assumptions ORDER BY assumption_key",
        "ddl": """
            assumption_key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            unit TEXT NOT NULL,
            note TEXT NOT NULL
        """,
        "indexes": [],
    },
    {
        "name": "daily_cogs",
        "select": """
            SELECT usage_date, customer_id, msp_id, devices_active, gb_ingested, gb_stored, events,
                   ingest_cost, storage_cost, compute_cost, allocated_cost, total_cogs
            FROM daily_cogs ORDER BY usage_date, customer_id
        """,
        "ddl": """
            usage_date DATE NOT NULL,
            customer_id TEXT NOT NULL,
            msp_id TEXT,
            devices_active INTEGER NOT NULL,
            gb_ingested NUMERIC(14, 6) NOT NULL,
            gb_stored NUMERIC(14, 6) NOT NULL,
            events BIGINT NOT NULL,
            ingest_cost NUMERIC(14, 2) NOT NULL,
            storage_cost NUMERIC(14, 2) NOT NULL,
            compute_cost NUMERIC(14, 2) NOT NULL,
            allocated_cost NUMERIC(14, 2) NOT NULL,
            total_cogs NUMERIC(14, 2) NOT NULL,
            PRIMARY KEY (usage_date, customer_id)
        """,
        "indexes": ["CREATE INDEX {s}_{n}_msp ON {q} (msp_id, usage_date)"],
    },
    {
        "name": "monthly_unit_economics",
        "select": """
            SELECT month, customer_id, msp_id, channel, industry, region, plan, days, device_days,
                   avg_active_devices, gb_ingested, events, ingest_cost, storage_cost, compute_cost,
                   allocated_cost, total_cogs, recognized_revenue, gross_margin, gross_margin_pct,
                   cogs_per_active_device, revenue_per_active_device
            FROM monthly_unit_economics ORDER BY month, customer_id, channel
        """,
        "ddl": """
            month TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            msp_id TEXT,
            channel TEXT NOT NULL,
            industry TEXT NOT NULL,
            region TEXT NOT NULL,
            plan TEXT NOT NULL,
            days INTEGER NOT NULL,
            device_days INTEGER NOT NULL,
            avg_active_devices NUMERIC(12, 2) NOT NULL,
            gb_ingested NUMERIC(14, 6) NOT NULL,
            events BIGINT NOT NULL,
            ingest_cost NUMERIC(14, 2) NOT NULL,
            storage_cost NUMERIC(14, 2) NOT NULL,
            compute_cost NUMERIC(14, 2) NOT NULL,
            allocated_cost NUMERIC(14, 2) NOT NULL,
            total_cogs NUMERIC(14, 2) NOT NULL,
            recognized_revenue NUMERIC(14, 2) NOT NULL,
            gross_margin NUMERIC(14, 2) NOT NULL,
            gross_margin_pct NUMERIC(8, 4),
            cogs_per_active_device NUMERIC(14, 2),
            revenue_per_active_device NUMERIC(14, 2),
            PRIMARY KEY (month, customer_id, channel)
        """,
        "indexes": [],
    },
    {
        "name": "monthly_customer_arr",
        "select": "SELECT month, customer_id, arr FROM monthly_customer_arr ORDER BY month, customer_id",
        "ddl": """
            month TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            arr NUMERIC(14, 2) NOT NULL,
            PRIMARY KEY (month, customer_id)
        """,
        "indexes": [],
    },
    {
        "name": "monthly_arr_bridge",
        "select": """
            SELECT month, starting_arr, new_arr, expansion_arr, contraction_arr, churned_arr, ending_arr,
                   nrr, grr, starting_logos, new_logos, churned_logos, ending_logos, logo_churn
            FROM monthly_arr_bridge ORDER BY month
        """,
        "ddl": """
            month TEXT PRIMARY KEY,
            starting_arr NUMERIC(14, 2) NOT NULL,
            new_arr NUMERIC(14, 2) NOT NULL,
            expansion_arr NUMERIC(14, 2) NOT NULL,
            contraction_arr NUMERIC(14, 2) NOT NULL,
            churned_arr NUMERIC(14, 2) NOT NULL,
            ending_arr NUMERIC(14, 2) NOT NULL,
            nrr NUMERIC(8, 4),
            grr NUMERIC(8, 4),
            starting_logos INTEGER NOT NULL,
            new_logos INTEGER NOT NULL,
            churned_logos INTEGER NOT NULL,
            ending_logos INTEGER NOT NULL,
            logo_churn NUMERIC(8, 4)
        """,
        "indexes": [],
    },
    {
        "name": "datalake_sources",
        "select": """
            SELECT source_id, customer_id, source_type, name, description
            FROM datalake_sources ORDER BY customer_id, source_type
        """,
        "ddl": """
            source_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            source_type TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL
        """,
        "indexes": [],
    },
    {
        "name": "datalake_entitlements",
        "select": """
            SELECT customer_id, contract_id, plan, base_retention_days, addon_retention_days,
                   retention_days, hot_days, addon_usd_per_seat_month, allowance_gb_per_seat_day,
                   overage_usd_per_gb
            FROM datalake_entitlements ORDER BY customer_id
        """,
        "ddl": """
            customer_id TEXT PRIMARY KEY,
            contract_id TEXT,
            plan TEXT NOT NULL,
            base_retention_days INTEGER NOT NULL,
            addon_retention_days INTEGER NOT NULL,
            retention_days INTEGER NOT NULL,
            hot_days INTEGER NOT NULL,
            addon_usd_per_seat_month NUMERIC(12, 2) NOT NULL,
            allowance_gb_per_seat_day NUMERIC(12, 4) NOT NULL,
            overage_usd_per_gb NUMERIC(12, 2) NOT NULL
        """,
        "indexes": [],
    },
    {
        "name": "datalake_daily_ingest",
        "select": """
            SELECT usage_date, customer_id, source_type, gb_ingested, events
            FROM datalake_daily_ingest ORDER BY usage_date, customer_id, source_type
        """,
        "ddl": """
            usage_date DATE NOT NULL,
            customer_id TEXT NOT NULL,
            source_type TEXT NOT NULL,
            gb_ingested NUMERIC(14, 6) NOT NULL,
            events BIGINT NOT NULL,
            PRIMARY KEY (usage_date, customer_id, source_type)
        """,
        "indexes": [],
    },
    {
        "name": "datalake_storage_daily",
        "select": """
            SELECT usage_date, customer_id, retention_days, hot_days, gb_ingested, gb_hot, gb_cold,
                   gb_stored, events, allowance_gb, overage_gb, ingest_cost, storage_cost, query_cost,
                   egress_cost, overage_revenue
            FROM datalake_storage_daily ORDER BY usage_date, customer_id
        """,
        "ddl": """
            usage_date DATE NOT NULL,
            customer_id TEXT NOT NULL,
            retention_days INTEGER NOT NULL,
            hot_days INTEGER NOT NULL,
            gb_ingested NUMERIC(14, 6) NOT NULL,
            gb_hot NUMERIC(14, 6) NOT NULL,
            gb_cold NUMERIC(14, 6) NOT NULL,
            gb_stored NUMERIC(14, 6) NOT NULL,
            events BIGINT NOT NULL,
            allowance_gb NUMERIC(14, 6) NOT NULL,
            overage_gb NUMERIC(14, 6) NOT NULL,
            ingest_cost NUMERIC(14, 2) NOT NULL,
            storage_cost NUMERIC(14, 2) NOT NULL,
            query_cost NUMERIC(14, 2) NOT NULL,
            egress_cost NUMERIC(14, 2) NOT NULL,
            overage_revenue NUMERIC(14, 2) NOT NULL,
            PRIMARY KEY (usage_date, customer_id)
        """,
        "indexes": [],
    },
    {
        "name": "datalake_transfers",
        "select": """
            SELECT transfer_id, bucket_start, customer_id, direction, source_type, activity,
                   form_factor, os_family, device_id, batch_count, gb, scanned_gb, events,
                   data_category, device_type, sensor_version, ingest_region, upload_type, compression,
                   severity_band, storage_tier, retention_tier, integration_vendor, status,
                   request_type, initiator_type, initiator_role, result_status, time_range_bucket
            FROM datalake_transfers ORDER BY bucket_start, transfer_id
        """,
        "ddl": """
            transfer_id INTEGER PRIMARY KEY,
            bucket_start TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            direction TEXT NOT NULL,
            source_type TEXT NOT NULL,
            activity TEXT NOT NULL,
            form_factor TEXT,
            os_family TEXT,
            device_id TEXT,
            batch_count INTEGER NOT NULL,
            gb NUMERIC(14, 6) NOT NULL,
            scanned_gb NUMERIC(14, 6) NOT NULL,
            events BIGINT NOT NULL,
            data_category TEXT,
            device_type TEXT,
            sensor_version TEXT,
            ingest_region TEXT,
            upload_type TEXT,
            compression TEXT,
            severity_band TEXT,
            storage_tier TEXT,
            retention_tier TEXT,
            integration_vendor TEXT,
            status TEXT,
            request_type TEXT,
            initiator_type TEXT,
            initiator_role TEXT,
            result_status TEXT,
            time_range_bucket TEXT
        """,
        "indexes": [
            "CREATE INDEX {s}_{n}_customer ON {q} (customer_id, bucket_start)",
            "CREATE INDEX {s}_{n}_category ON {q} (data_category)",
            "CREATE INDEX {s}_{n}_tier ON {q} (storage_tier)",
            "CREATE INDEX {s}_{n}_request ON {q} (request_type)",
        ],
    },
    {
        "name": "datalake_queries",
        "select": """
            SELECT query_id, queried_at, customer_id, actor, query_type, query_text, scanned_gb,
                   result_rows, duration_ms, cost_usd, origin, request_type, initiator_type,
                   initiator_role, data_category, storage_tier, result_status, time_range_bucket
            FROM datalake_queries ORDER BY queried_at, query_id
        """,
        "ddl": """
            query_id TEXT PRIMARY KEY,
            queried_at TIMESTAMPTZ NOT NULL,
            customer_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            query_type TEXT NOT NULL,
            query_text TEXT NOT NULL,
            scanned_gb NUMERIC(14, 4) NOT NULL,
            result_rows INTEGER NOT NULL,
            duration_ms INTEGER NOT NULL,
            cost_usd NUMERIC(14, 2) NOT NULL,
            origin TEXT NOT NULL,
            request_type TEXT,
            initiator_type TEXT,
            initiator_role TEXT,
            data_category TEXT,
            storage_tier TEXT,
            result_status TEXT,
            time_range_bucket TEXT
        """,
        "indexes": ["CREATE INDEX {s}_{n}_customer ON {q} (customer_id, queried_at)"],
    },
    {
        "name": "datalake_manifest",
        "select": "SELECT id, grain, detail, transfer_rows, note FROM datalake_manifest",
        "ddl": """
            id INTEGER PRIMARY KEY,
            grain TEXT NOT NULL,
            detail TEXT NOT NULL,
            transfer_rows INTEGER NOT NULL,
            note TEXT NOT NULL
        """,
        "indexes": [],
    },
]


def open_sqlite(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(f"no sqlite extract at {path}. Run without --skip-generate.")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def table_counts(sqlite_conn: sqlite3.Connection) -> dict[str, int]:
    counts = {}
    for spec in TABLES:
        counts[spec["name"]] = sqlite_conn.execute(f"SELECT COUNT(*) AS n FROM {spec['name']}").fetchone()["n"]
    counts["unit_economics_rates"] = len(rate_rows())
    return counts


def window_days(sqlite_conn: sqlite3.Connection) -> int:
    row = sqlite_conn.execute("SELECT MIN(upload_date) AS s, MAX(upload_date) AS e FROM device_daily_uploads").fetchone()
    if not row["s"]:
        return 0
    start = date.fromisoformat(row["s"])
    end = date.fromisoformat(row["e"])
    return (end - start).days + 1


def _adapt(value, boolean: bool):
    if boolean:
        return bool(value) if value is not None else None
    return value


def column_names(spec: dict) -> list[str]:
    names = []
    for raw in spec["ddl"].splitlines():
        line = raw.strip().rstrip(",")
        if not line or line.upper().startswith("PRIMARY KEY"):
            continue
        names.append(line.split()[0])
    return names


def iter_rows(sqlite_conn: sqlite3.Connection, spec: dict, limit: int | None):
    sql = spec["select"]
    if limit is not None:
        sql = f"SELECT * FROM ({sql}) AS src LIMIT {int(limit)}"
    bools = spec.get("bools", set())
    columns = column_names(spec)
    for row in sqlite_conn.execute(sql):
        yield tuple(_adapt(row[name], name in bools) for name in columns)


def create_table(pg, schema: str, spec: dict) -> None:
    qualified = f"{schema}.{spec['name']}"
    pg.execute(f"CREATE TABLE {qualified} ({spec['ddl']})")


def create_indexes(pg, schema: str, spec: dict) -> None:
    qualified = f"{schema}.{spec['name']}"
    for template in spec["indexes"]:
        pg.execute(template.format(s=schema, n=spec["name"], q=qualified))


def copy_table(pg, schema: str, spec: dict, sqlite_conn: sqlite3.Connection, limit: int | None = None) -> int:
    columns = column_names(spec)
    sql = f"COPY {schema}.{spec['name']} ({', '.join(columns)}) FROM STDIN"
    count = 0
    with pg.cursor() as cursor:
        with cursor.copy(sql) as copy:
            for row in iter_rows(sqlite_conn, spec, limit):
                copy.write_row(row)
                count += 1
                if limit is None and count % 500000 == 0:
                    print(f"  {spec['name']}: {count} rows")
    return count


def measure_bytes_per_row(pg, spec: dict, sqlite_conn: sqlite3.Connection) -> tuple[int, int]:
    """Load a sample with the real indexes and return (bytes_per_row, sample_rows)."""
    total = sqlite_conn.execute(f"SELECT COUNT(*) AS n FROM {spec['name']}").fetchone()["n"]
    if total == 0:
        return 0, 0
    sample = min(SAMPLE_ROWS, total)
    pg.execute(f"DROP SCHEMA IF EXISTS {SAMPLE_SCHEMA} CASCADE")
    pg.execute(f"CREATE SCHEMA {SAMPLE_SCHEMA}")
    create_table(pg, SAMPLE_SCHEMA, spec)
    loaded = copy_table(pg, SAMPLE_SCHEMA, spec, sqlite_conn, limit=sample)
    create_indexes(pg, SAMPLE_SCHEMA, spec)
    pg.execute(f"ANALYZE {SAMPLE_SCHEMA}.{spec['name']}")
    size = pg.execute(f"SELECT pg_total_relation_size('{SAMPLE_SCHEMA}.{spec['name']}')").fetchone()[0]
    pg.execute(f"DROP SCHEMA IF EXISTS {SAMPLE_SCHEMA} CASCADE")
    if not loaded:
        return 0, 0
    return int(size / loaded), loaded


def estimate_dbt_bytes(counts: dict[str, int]) -> int:
    """Allowance for tables built by ``dana-sullivan/xdr-analytics``.

    Views are free. Marts are aggregates. The lake usage mart keeps a
    fraction of the transfer grain, not a second copy of
    ``device_daily_uploads``. Customer-day marts are a few thousand rows.
    """
    transfers = counts.get("datalake_transfers", 0)
    storage_days = counts.get("datalake_storage_daily", 0)
    return int(12 * 1024 * 1024 + storage_days * 600 + transfers * 80)


def project_bytes(counts: dict[str, int], per_row: dict[str, int], dbt_bytes: int) -> int:
    raw = 0
    for name, count in counts.items():
        raw += count * per_row.get(name, 400)
    return raw + dbt_bytes


def format_mb(nbytes: int) -> str:
    return f"{nbytes / 1024 / 1024:.1f} MB"


def collapse_transfers(sqlite_conn: sqlite3.Connection) -> int:
    """Roll hourly lake buckets up to the calendar day. Sums are preserved."""
    hourly = sqlite_conn.execute(
        "SELECT COUNT(*) AS n FROM datalake_transfers WHERE bucket_start LIKE '%T%'"
    ).fetchone()["n"]
    if not hourly:
        return 0
    sqlite_conn.execute("DROP TABLE IF EXISTS datalake_transfers_daily")
    sqlite_conn.execute(
        """
        CREATE TABLE datalake_transfers_daily AS
        SELECT
            ROW_NUMBER() OVER () AS transfer_id,
            substr(bucket_start, 1, 10) AS bucket_start,
            customer_id,
            direction,
            source_type,
            activity,
            form_factor,
            os_family,
            NULL AS device_id,
            SUM(batch_count) AS batch_count,
            printf('%.6f', SUM(CAST(gb AS REAL))) AS gb,
            printf('%.6f', SUM(CAST(scanned_gb AS REAL))) AS scanned_gb,
            SUM(events) AS events,
            data_category,
            device_type,
            sensor_version,
            ingest_region,
            upload_type,
            compression,
            severity_band,
            storage_tier,
            retention_tier,
            integration_vendor,
            status,
            request_type,
            initiator_type,
            initiator_role,
            result_status,
            time_range_bucket
        FROM datalake_transfers
        GROUP BY
            substr(bucket_start, 1, 10), customer_id, direction, source_type, activity,
            form_factor, os_family, data_category, device_type, sensor_version, ingest_region,
            upload_type, compression, severity_band, storage_tier, retention_tier,
            integration_vendor, status, request_type, initiator_type, initiator_role,
            result_status, time_range_bucket
        """
    )
    sqlite_conn.execute("DROP TABLE datalake_transfers")
    sqlite_conn.execute("ALTER TABLE datalake_transfers_daily RENAME TO datalake_transfers")
    new_count = sqlite_conn.execute("SELECT COUNT(*) AS n FROM datalake_transfers").fetchone()["n"]
    sqlite_conn.execute(
        """
        UPDATE datalake_manifest
        SET grain = 'daily',
            transfer_rows = ?,
            note = note || ' Loader rolled hourly buckets up to the calendar day so the extract fits the size cap.'
        """,
        (new_count,),
    )
    sqlite_conn.commit()
    return new_count


def trim_history(store: UsageStore, keep_days: int) -> None:
    with store.connect() as conn:
        bounds = conn.execute("SELECT MIN(upload_date) AS s, MAX(upload_date) AS e FROM device_daily_uploads").fetchone()
        end = date.fromisoformat(bounds["e"])
        start = end - timedelta(days=keep_days - 1)
        conn.execute("DELETE FROM device_daily_uploads WHERE upload_date < ?", (start.isoformat(),))
        write_datalake(conn, start, end)
        write_economics(conn, start, end)
        print(f"trimmed history to {start.isoformat()} .. {end.isoformat()} ({keep_days} days) and rebuilt the lake")


def fit_to_cap(store: UsageStore, pg, cap_bytes: int) -> dict[str, int]:
    """Estimate, then downsize until the projection fits. Refuse if it cannot."""
    sqlite_conn = open_sqlite(store.db_path)
    actions: list[str] = []

    def per_row_map() -> dict[str, int]:
        measured = {}
        for spec in TABLES:
            count = sqlite_conn.execute(f"SELECT COUNT(*) AS n FROM {spec['name']}").fetchone()["n"]
            if count >= 5000 and spec["name"] in {"device_daily_uploads", "datalake_transfers", "devices"}:
                bpr, sample = measure_bytes_per_row(pg, spec, sqlite_conn)
                measured[spec["name"]] = bpr
                print(f"sample {spec['name']}: {bpr} bytes/row from {sample} rows")
            elif count:
                measured[spec["name"]] = 400
        measured["unit_economics_rates"] = 200
        return measured

    def projected() -> tuple[int, dict[str, int], int]:
        counts = table_counts(sqlite_conn)
        rates = per_row_map()
        dbt_bytes = estimate_dbt_bytes(counts)
        return project_bytes(counts, rates, dbt_bytes), counts, dbt_bytes

    total, counts, dbt_bytes = projected()
    print(
        f"projected total {format_mb(total)} "
        f"(xdr-analytics allowance {format_mb(dbt_bytes)}, cap {format_mb(cap_bytes)})"
    )
    if total <= cap_bytes:
        sqlite_conn.close()
        return counts

    if counts["datalake_transfers"]:
        collapsed = collapse_transfers(sqlite_conn)
        if collapsed:
            actions.append(f"collapsed transfers to {collapsed} daily rows")
            total, counts, dbt_bytes = projected()
            print(f"after collapse {format_mb(total)}")

    while total > cap_bytes:
        days = window_days(sqlite_conn)
        floor = 30 if days < 90 else 90
        if days <= floor:
            sqlite_conn.close()
            raise SystemExit(
                f"refusing to load: projected {format_mb(total)} still exceeds "
                f"{format_mb(cap_bytes)} at {days} days. "
                "Lower --days or --device-scale. Actions: " + (", ".join(actions) or "none")
            )
        keep = max(floor, int(days * cap_bytes / total * 0.95))
        if keep >= days:
            keep = days - 15
        sqlite_conn.close()
        trim_history(store, keep)
        actions.append(f"trimmed to {keep} days")
        sqlite_conn = open_sqlite(store.db_path)
        if sqlite_conn.execute("SELECT COUNT(*) FROM datalake_transfers WHERE bucket_start LIKE '%T%'").fetchone()[0]:
            # A rebuild restores hourly rows. Collapse again if we already had to.
            if any(action.startswith("collapsed") for action in actions):
                collapse_transfers(sqlite_conn)
        total, counts, dbt_bytes = projected()
        print(f"after trim {format_mb(total)}")

    if actions:
        print("downsized: " + "; ".join(actions))
    sqlite_conn.close()
    return counts


def load_rates(pg) -> int:
    pg.execute(
        f"""
        CREATE TABLE {RAW_SCHEMA}.unit_economics_rates (
            assumption_key TEXT PRIMARY KEY,
            value NUMERIC NOT NULL,
            unit TEXT NOT NULL,
            note TEXT NOT NULL
        )
        """
    )
    rows = rate_rows()
    with pg.cursor() as cursor:
        with cursor.copy(
            f"COPY {RAW_SCHEMA}.unit_economics_rates (assumption_key, value, unit, note) FROM STDIN"
        ) as copy:
            for row in rows:
                copy.write_row(row)
    return len(rows)


def replace_schema(pg, sqlite_path: Path) -> dict[str, int]:
    pg.execute(f"DROP SCHEMA IF EXISTS {RAW_SCHEMA} CASCADE")
    pg.execute(f"CREATE SCHEMA {RAW_SCHEMA}")
    sqlite_conn = open_sqlite(sqlite_path)
    counts = {}
    try:
        for spec in TABLES:
            print(f"loading {spec['name']}")
            create_table(pg, RAW_SCHEMA, spec)
            counts[spec["name"]] = copy_table(pg, RAW_SCHEMA, spec, sqlite_conn)
            create_indexes(pg, RAW_SCHEMA, spec)
        counts["unit_economics_rates"] = load_rates(pg)
    finally:
        sqlite_conn.close()
    pg.execute(
        f"""
        CREATE TABLE {RAW_SCHEMA}.load_manifest (
            loaded_at TIMESTAMPTZ NOT NULL,
            source_start DATE,
            source_end DATE,
            customers INTEGER NOT NULL,
            msps INTEGER NOT NULL,
            devices INTEGER NOT NULL,
            upload_rows INTEGER NOT NULL,
            transfer_rows INTEGER NOT NULL,
            note TEXT NOT NULL
        )
        """
    )
    return counts


def write_manifest(pg, counts: dict[str, int], note: str) -> None:
    sqlite_note = note
    pg.execute(
        f"""
        INSERT INTO {RAW_SCHEMA}.load_manifest (
            loaded_at, source_start, source_end, customers, msps, devices, upload_rows, transfer_rows, note
        )
        SELECT NOW(), MIN(upload_date), MAX(upload_date), %s, %s, %s, %s, %s, %s
        FROM {RAW_SCHEMA}.device_daily_uploads
        """,
        (
            counts.get("customers", 0),
            counts.get("msps", 0),
            counts.get("devices", 0),
            counts.get("device_daily_uploads", 0),
            counts.get("datalake_transfers", 0),
            sqlite_note,
        ),
    )


def report_size(pg, dbt_schema: str) -> int:
    rows = pg.execute(
        """
        SELECT n.nspname AS schema_name,
               SUM(pg_total_relation_size(c.oid))::bigint AS bytes
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'm', 'p')
          AND (
            n.nspname = %s
            OR n.nspname = %s
            OR n.nspname LIKE %s
          )
        GROUP BY n.nspname
        ORDER BY n.nspname
        """,
        (RAW_SCHEMA, dbt_schema, dbt_schema + r"\_%"),
    ).fetchall()
    total = 0
    if not rows:
        print("no apparition relations found")
        return 0
    for schema_name, nbytes in rows:
        total += nbytes
        print(f"schema {schema_name}: {format_mb(nbytes)} ({nbytes} bytes)")
    print(f"total apparition_raw + {dbt_schema}*: {format_mb(total)} ({total} bytes)")
    return total


def generate(store: UsageStore, days: int, customers: int, device_scale: float, grain: str) -> dict:
    patch_lake_grain(grain)
    print(
        f"generating days={days} customers={customers} device_scale={device_scale} "
        f"lake_grain={grain} detail=class"
    )
    info = backfill(
        store,
        days=days,
        customer_count=customers,
        device_scale=device_scale,
        target_mb=0,
        progress=print,
    )
    print(
        f"backfill {info['start']} to {info['end']}: "
        f"{info['customers']} customers, {info['devices']} devices, "
        f"{info['upload_rows']} uploads, latest DAD {info['latest_active_devices']}"
    )
    return info


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Load a Apparition extract into Postgres schema apparition_raw.")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help=f"History ending today. Default {DEFAULT_DAYS}.")
    parser.add_argument("--customers", type=int, default=16, help="Named customers to keep. Default 16.")
    parser.add_argument("--device-scale", type=float, default=1.0, help="Fleet multiplier. Default 1 (the app's full book).")
    parser.add_argument("--lake-grain", choices=("hourly", "daily"), default="hourly", help="Lake transfer buckets. Default hourly.")
    parser.add_argument("--max-mb", type=int, default=DEFAULT_CAP_MB, help=f"Refuse or downsize above this many MB. Default {DEFAULT_CAP_MB}.")
    parser.add_argument("--bigger", action="store_true", help="Use 365 days at full fleet. The cap still applies.")
    parser.add_argument("--skip-generate", action="store_true", help="Load the sqlite extract already in --data-dir.")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "analytics")
    parser.add_argument("--report-size", action="store_true", help="Print relation sizes and exit without loading.")
    parser.add_argument(
        "--dbt-schema",
        default=os.environ.get("DBT_SCHEMA", "devbot"),
        help="Schema written by dana-sullivan/xdr-analytics. Default devbot, or DBT_SCHEMA.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.max_mb < 1:
        raise SystemExit("--max-mb must be at least 1")
    if args.report_size:
        with connect() as pg:
            report_size(pg, args.dbt_schema)
        return 0
    days = 365 if args.bigger else args.days
    grain = "hourly" if args.bigger else args.lake_grain
    store = UsageStore(args.data_dir)
    if not args.skip_generate:
        generate(store, days, args.customers, args.device_scale, grain)
    else:
        patch_lake_grain(grain)
    cap_bytes = args.max_mb * 1024 * 1024
    with connect() as pg:
        counts = fit_to_cap(store, pg, cap_bytes)
        print("row counts before load:")
        for name in sorted(counts):
            print(f"  {name}: {counts[name]}")
        loaded = replace_schema(pg, store.db_path)
        sqlite_conn = open_sqlite(store.db_path)
        try:
            history_days = window_days(sqlite_conn)
        finally:
            sqlite_conn.close()
        note = (
            f"days={history_days} device_scale={args.device_scale} "
            f"customers={args.customers} lake_grain={grain} cap_mb={args.max_mb}"
        )
        write_manifest(pg, loaded, note)
        print("loaded row counts:")
        for name in sorted(loaded):
            print(f"  {name}: {loaded[name]}")
        report_size(pg, args.dbt_schema)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except psycopg.Error as exc:
        print(f"postgres error: {redact(exc)}", file=sys.stderr)
        raise SystemExit(1) from None
