"""Per-tenant data lake. Sources, retention, and queries are simulated.

Endpoint gigabytes are the sensor upload stream. The other sources are a
deterministic fraction of that stream. Nothing here scans a real disk or runs
a query outside this process.
"""

from __future__ import annotations

import zlib
from datetime import date, timedelta
from decimal import Decimal

from apparition.economics import (
    _in_force,
    _seats_on,
    gb_from_bytes,
    load_assumptions,
    stored_gb,
    variable_costs,
)

SOURCES = (
    ("endpoint", "Apparition sensor", "Endpoint telemetry from the Apparition agent."),
    ("identity", "Lumen Directory", "Sign-ins and directory changes."),
    ("email", "Posthorn Mail", "Mail gateway metadata."),
    ("cloud", "Nimbus Trail", "Cloud audit events."),
    ("network", "Kiln Flow", "Flow and connection metadata."),
    ("firewall", "Kiln Firewall", "Firewall allow and deny decisions."),
    ("third_party", "Third bell", "Ticketing and intel feeds."),
)

# Extra sources as a share of that day's endpoint gigabytes.
SOURCE_SHARE = {
    "Hospital": {"identity": "0.04", "email": "0.03", "cloud": "0.02", "network": "0.05", "firewall": "0.04", "third_party": "0.03"},
    "Healthcare": {"identity": "0.06", "email": "0.04", "cloud": "0.02", "network": "0.04", "firewall": "0.03", "third_party": "0.04"},
    "Banking": {"identity": "0.16", "email": "0.10", "cloud": "0.04", "network": "0.08", "firewall": "0.07", "third_party": "0.05"},
    "Credit union": {"identity": "0.10", "email": "0.08", "cloud": "0.02", "network": "0.05", "firewall": "0.04", "third_party": "0.03"},
    "Legal": {"identity": "0.07", "email": "0.12", "cloud": "0.02", "network": "0.02", "firewall": "0.02", "third_party": "0.02"},
    "Retail": {"identity": "0.05", "email": "0.03", "cloud": "0.06", "network": "0.06", "firewall": "0.05", "third_party": "0.04"},
    "University": {"identity": "0.04", "email": "0.03", "cloud": "0.03", "network": "0.02", "firewall": "0.02", "third_party": "0.02"},
    "Government": {"identity": "0.08", "email": "0.06", "cloud": "0.03", "network": "0.05", "firewall": "0.05", "third_party": "0.04"},
    "Energy": {"identity": "0.04", "email": "0.02", "cloud": "0.04", "network": "0.10", "firewall": "0.10", "third_party": "0.08"},
    "Manufacturing": {"identity": "0.04", "email": "0.02", "cloud": "0.05", "network": "0.07", "firewall": "0.06", "third_party": "0.06"},
    "Technology": {"identity": "0.08", "email": "0.03", "cloud": "0.30", "network": "0.03", "firewall": "0.02", "third_party": "0.08"},
    "MSSP": {"identity": "0.06", "email": "0.03", "cloud": "0.08", "network": "0.06", "firewall": "0.05", "third_party": "0.12"},
}

# Events per ingested gigabyte for the non-endpoint sources. Endpoint events
# are the sensor counts already stored on the upload rows.
EVENTS_PER_GB = {
    "identity": 8_000_000,
    "email": 2_000_000,
    "cloud": 1_500_000,
    "network": 500_000,
    "firewall": 350_000,
    "third_party": 400_000,
}

# Relative size of a non-endpoint source. Process and connection data are the heavy ones.
CATEGORY_SIZE = {
    "heartbeat": Decimal("0.04"),
    "inventory": Decimal("0.25"),
    "alert": Decimal("0.35"),
    "vulnerability": Decimal("0.40"),
    "auth": Decimal("0.70"),
    "registry": Decimal("0.75"),
    "dns": Decimal("0.90"),
    "file": Decimal("1.05"),
    "process": Decimal("1.45"),
    "network_conn": Decimal("1.60"),
}
TIER_COST = {"hot": Decimal("1"), "warm": Decimal("1.5"), "cold": Decimal("2.5"), "archive": Decimal("4")}
RANGE_SIZE = {"1h": Decimal("0.35"), "24h": Decimal("1"), "7d": Decimal("1.8"), "30d": Decimal("3.0"), "90d+": Decimal("5")}
VENDOR = {
    "endpoint": "Apparition sensor",
    "identity": "Lumen Directory",
    "email": "Posthorn",
    "cloud": "Nimbus Trail",
    "network": "Kiln Flow",
    "firewall": "Kiln Firewall",
    "third_party": "Third bell",
}
REQUEST_TYPE = {
    "search": "search",
    "hunt": "threat_hunt",
    "export": "export",
    "report": "report",
    "api": "api_pull",
    "timeline": "investigation_timeline",
}

# Paid add-ons on top of the plan retention in config/unit_economics.toml.
# extra_days lengthens the archive. extra_hot lengthens the indexed window.
ADDONS = {
    "blackbriar": {"extra_days": 90, "extra_hot": 0, "kind": "retention"},
    "lakeshore": {"extra_days": 0, "extra_hot": 90, "kind": "hot"},
    "hartmoor": {"extra_days": 0, "extra_hot": 0, "kind": "none"},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS datalake_sources (
    source_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS datalake_entitlements (
    customer_id TEXT PRIMARY KEY,
    contract_id TEXT,
    plan TEXT NOT NULL,
    base_retention_days INTEGER NOT NULL,
    addon_retention_days INTEGER NOT NULL,
    retention_days INTEGER NOT NULL,
    hot_days INTEGER NOT NULL,
    addon_usd_per_seat_month TEXT NOT NULL,
    allowance_gb_per_seat_day TEXT NOT NULL,
    overage_usd_per_gb TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS datalake_daily_ingest (
    usage_date TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    gb_ingested TEXT NOT NULL,
    events INTEGER NOT NULL,
    PRIMARY KEY (usage_date, customer_id, source_type)
);
CREATE INDEX IF NOT EXISTS idx_lake_ingest_customer ON datalake_daily_ingest(customer_id, usage_date);
CREATE TABLE IF NOT EXISTS datalake_storage_daily (
    usage_date TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    retention_days INTEGER NOT NULL,
    hot_days INTEGER NOT NULL,
    gb_ingested TEXT NOT NULL,
    gb_hot TEXT NOT NULL,
    gb_cold TEXT NOT NULL,
    gb_stored TEXT NOT NULL,
    events INTEGER NOT NULL,
    allowance_gb TEXT NOT NULL,
    overage_gb TEXT NOT NULL,
    ingest_cost TEXT NOT NULL,
    storage_cost TEXT NOT NULL,
    query_cost TEXT NOT NULL,
    egress_cost TEXT NOT NULL,
    overage_revenue TEXT NOT NULL,
    PRIMARY KEY (usage_date, customer_id)
);
CREATE TABLE IF NOT EXISTS datalake_transfers (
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
    gb TEXT NOT NULL,
    scanned_gb TEXT NOT NULL,
    events INTEGER NOT NULL,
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
);
CREATE INDEX IF NOT EXISTS idx_lake_transfers_customer ON datalake_transfers(customer_id, bucket_start);
CREATE TABLE IF NOT EXISTS datalake_manifest (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    grain TEXT NOT NULL,
    detail TEXT NOT NULL,
    transfer_rows INTEGER NOT NULL,
    note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS datalake_queries (
    query_id TEXT PRIMARY KEY,
    queried_at TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    query_type TEXT NOT NULL,
    query_text TEXT NOT NULL,
    scanned_gb TEXT NOT NULL,
    result_rows INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    cost_usd TEXT NOT NULL,
    origin TEXT NOT NULL,
    request_type TEXT,
    initiator_type TEXT,
    initiator_role TEXT,
    data_category TEXT,
    storage_tier TEXT,
    result_status TEXT,
    time_range_bucket TEXT
);
CREATE INDEX IF NOT EXISTS idx_lake_queries_customer ON datalake_queries(customer_id, queried_at);
"""


def _crc(text: str) -> int:
    return zlib.crc32(text.encode()) & 0xFFFFFFFF


def _text(value: Decimal, places: str = "0.000001") -> str:
    return f"{Decimal(value).quantize(Decimal(places))}"


def _money(value: Decimal) -> str:
    return f"{Decimal(value).quantize(Decimal('0.01'))}"


def share_for(industry: str, source_type: str) -> Decimal:
    if source_type == "endpoint":
        return Decimal(1)
    return Decimal(SOURCE_SHARE.get(industry, SOURCE_SHARE["Technology"]).get(source_type, "0"))


def overage_gb(ingested: Decimal, allowance: Decimal) -> Decimal:
    extra = ingested - allowance
    return extra if extra > 0 else Decimal(0)


def query_cost(scanned_gb: Decimal, rate: Decimal | None = None) -> Decimal:
    price = rate if rate is not None else load_assumptions().query_usd_per_gb
    return (scanned_gb * price).quantize(Decimal("0.01"))


def entitlement_for(customer: dict, contracts: list[dict], changes: list[dict], day: str) -> dict:
    """Retention, allowance, and add-on price in force for one tenant on one day."""
    assumptions = load_assumptions()
    plan = customer["plan"]
    hot_days, total_days = assumptions.retention_for(plan)
    contract = None
    for row in contracts:
        if row["buyer"] != customer["customer_id"]:
            continue
        if row["contract_type"] not in {"direct", "msp_customer"}:
            continue
        if _in_force(row, day):
            contract = row
            break
    seats = _seats_on(contract, changes, day) if contract else int(customer.get("device_count") or 0)
    addon = ADDONS.get(customer["customer_id"], {"extra_days": 0, "extra_hot": 0, "kind": "none"})
    retention_days = total_days + int(addon["extra_days"])
    hot = min(retention_days, hot_days + int(addon["extra_hot"]))
    if addon["kind"] == "hot":
        price = assumptions.hot_addon_usd_per_seat_month
    elif addon["kind"] == "retention":
        price = assumptions.retention_addon_usd_per_seat_month
    else:
        price = Decimal(0)
    allowance_per_seat = assumptions.allowance_gb_per_seat_day.get(plan, Decimal("0.05"))
    return {
        "customer_id": customer["customer_id"],
        "contract_id": None if contract is None else contract["contract_id"],
        "plan": plan,
        "seats": seats,
        "base_retention_days": total_days,
        "addon_retention_days": int(addon["extra_days"]) + int(addon["extra_hot"]),
        "retention_days": retention_days,
        "hot_days": hot,
        "addon_usd_per_seat_month": price,
        "allowance_gb_per_seat_day": allowance_per_seat,
        "allowance_gb": allowance_per_seat * Decimal(seats),
        "overage_usd_per_gb": assumptions.overage_usd_per_gb,
    }


METADATA_NOTE = (
    "Metadata only. Each row is a size and a time for an upload or a download. "
    "No security event payloads are stored."
)

EGRESS_PLAN = {
    "Hospital": {"search": 8, "hunt": 2, "export": 1, "report": 2, "api": 4, "timeline": 1},
    "Healthcare": {"search": 4, "hunt": 1, "export": 1, "report": 1, "api": 2},
    "Banking": {"search": 6, "hunt": 2, "export": 1, "report": 1, "api": 4},
    "Credit union": {"search": 2, "hunt": 1, "export": 0, "report": 1, "api": 1},
    "Legal": {"search": 2, "hunt": 0, "export": 1, "report": 1, "api": 1},
    "Retail": {"search": 2, "hunt": 0, "export": 1, "report": 1, "api": 2},
    "University": {"search": 2, "hunt": 0, "export": 0, "report": 1, "api": 1},
    "Government": {"search": 3, "hunt": 1, "export": 1, "report": 1, "api": 2},
    "Energy": {"search": 5, "hunt": 2, "export": 1, "report": 1, "api": 3},
    "Manufacturing": {"search": 3, "hunt": 1, "export": 1, "report": 1, "api": 2},
    "Technology": {"search": 4, "hunt": 1, "export": 1, "report": 1, "api": 8},
    "MSSP": {"search": 6, "hunt": 3, "export": 2, "report": 2, "api": 8, "timeline": 1},
}

SCAN_GB = {
    "search": (Decimal("1"), Decimal("18")),
    "hunt": (Decimal("12"), Decimal("90")),
    "export": (Decimal("0.4"), Decimal("6")),
    "report": (Decimal("3"), Decimal("24")),
    "api": (Decimal("0.2"), Decimal("3")),
    "timeline": (Decimal("8"), Decimal("40")),
}
# Share of the scanned volume that actually leaves the tenant.
EGRESS_FRACTION = {
    "search": Decimal("0.01"),
    "hunt": Decimal("0.02"),
    "export": Decimal("0.80"),
    "report": Decimal("0.08"),
    "api": Decimal("0.70"),
    "timeline": Decimal("0.05"),
}


def os_family(os_name: str) -> str:
    if os_name.startswith("macOS"):
        return "macos"
    if os_name.startswith("Ubuntu") or "Linux" in os_name:
        return "linux"
    return "windows"


def hour_weights(industry: str, form_factor: str, weekday: bool) -> list[Decimal]:
    """Share of a day's uploads in each hour. Servers stay flatter than laptops."""
    weights = []
    always = industry in {"Hospital", "Energy", "MSSP"}
    for hour in range(24):
        if form_factor == "server":
            weight = Decimal("0.85") if hour < 6 else Decimal("1")
        elif weekday and 8 <= hour <= 17:
            weight = Decimal("1.5")
        elif weekday and 7 <= hour <= 20:
            weight = Decimal("0.55")
        elif weekday:
            weight = Decimal("0.08")
        elif 10 <= hour <= 16:
            weight = Decimal("0.30")
        else:
            weight = Decimal("0.05")
        if always and form_factor != "server":
            weight = max(weight, Decimal("0.40"))
        weights.append(weight)
    return _normalize(weights)


def source_hour_weights(source: str, industry: str, weekday: bool) -> list[Decimal]:
    if source == "network":
        return hour_weights(industry, "server", weekday)
    weights = []
    for hour in range(24):
        if source == "email" and weekday and hour in {8, 9, 10, 14, 15}:
            weight = Decimal("1.8")
        elif source == "identity" and weekday and hour in {8, 9, 17, 18}:
            weight = Decimal("1.8")
        elif source == "cloud" and weekday and 9 <= hour <= 17:
            weight = Decimal("1.3")
        elif weekday and 8 <= hour <= 18:
            weight = Decimal("1")
        else:
            weight = Decimal("0.25") if weekday else Decimal("0.12")
        if industry in {"Hospital", "Energy", "MSSP"}:
            weight = max(weight, Decimal("0.45"))
        weights.append(weight)
    return _normalize(weights)


def _normalize(weights: list[Decimal]) -> list[Decimal]:
    total = sum(weights, Decimal(0))
    shares = [item / total for item in weights]
    shares[-1] = Decimal(1) - sum(shares[:-1], Decimal(0))
    return shares


def spread(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split a total across weights. The last bucket absorbs rounding so the sum matches."""
    if not weights:
        return []
    allocated = Decimal(0)
    parts = []
    for index, weight in enumerate(weights):
        if index == len(weights) - 1:
            parts.append(total - allocated)
        else:
            part = total * weight
            parts.append(part)
            allocated += part
    return parts


def batch_count(source: str, form_factor: str | None, hour: int, weekday: bool) -> int:
    """How many upload batches this hour represents. The batches themselves are not stored."""
    if source == "endpoint" and form_factor == "server":
        return 12
    if source == "endpoint" and weekday and 8 <= hour <= 18:
        return 6
    if source == "endpoint" and weekday:
        return 2
    if source == "network":
        return 6
    if source in {"identity", "email"} and weekday and 8 <= hour <= 18:
        return 4
    return 1


def resolve_detail(requested: str, device_rows: int, cap: int) -> str:
    if requested == "device" and device_rows > cap:
        return "class"
    if requested not in {"device", "class", "source"}:
        return "class"
    return requested


def egress_counts(industry: str, weekday: bool) -> dict[str, int]:
    base = EGRESS_PLAN.get(industry, EGRESS_PLAN["Technology"])
    if weekday:
        scale = Decimal(1)
    elif industry in {"Hospital", "Energy", "MSSP"}:
        scale = Decimal("0.6")
    else:
        scale = Decimal("0.25")
    return {name: int(Decimal(count) * scale) for name, count in base.items()}


def _ingest_pieces(class_rows, detail, endpoint_gb, endpoint_events, industry, customer_id, day):
    pieces = []
    if detail in {"class", "device"} and class_rows:
        for row in class_rows:
            pieces.append((
                "endpoint",
                gb_from_bytes(int(row["bytes"])),
                int(row["events"]),
                row["form_factor"],
                os_family(row["os"]),
                row["device_id"] or None,
            ))
    else:
        pieces.append(("endpoint", endpoint_gb, endpoint_events, None, None, None))
    if endpoint_gb == 0:
        return [piece for piece in pieces if piece[1] != 0 or piece[2] != 0]
    for source_type, _name, _description in SOURCES:
        if source_type == "endpoint":
            continue
        swing = Decimal(_crc(f"src|{customer_id}|{source_type}|{day}") % 200) / Decimal(1000)
        category = category_for(source_type, 12, _crc(f"src|{customer_id}|{source_type}|{day}"))
        gb = endpoint_gb * share_for(industry, source_type) * (Decimal("0.90") + swing) * CATEGORY_SIZE.get(category, Decimal(1))
        events = int(gb * EVENTS_PER_GB[source_type])
        pieces.append((source_type, gb, events, None, None, None))
    return pieces


def retention_label(days: int) -> str:
    for tier in (30, 90, 180, 365):
        if days <= tier:
            return f"{tier}d"
    return "365d"


def ingest_region(region: str) -> str:
    if region in {"us-west", "us-mountain"}:
        return "us-west"
    if region == "eu-central":
        return "eu-central"
    if region == "uk":
        return "eu-west"
    if region == "apac":
        return "apac"
    if region == "latam":
        return "sa-east"
    return "us-east"


def device_type_for(form: str | None, family: str | None, industry: str, stamp: int) -> str | None:
    if form == "laptop":
        if industry in {"University", "Technology"} and stamp % 11 == 0:
            return "mobile"
        if industry in {"Banking", "Government", "Legal"} and stamp % 4 == 0:
            return "workstation"
        return "laptop"
    if form == "server":
        if family == "linux" and industry == "Technology" and stamp % 2 == 0:
            return "container"
        if family == "linux" and stamp % 3 == 0:
            return "vm"
        return "server"
    return None


def category_for(source: str, hour: int | None, stamp: int) -> str:
    if source == "endpoint":
        if hour is not None and 9 <= hour <= 17:
            return "process" if hour % 2 == 0 else "network_conn"
        if hour is not None and hour % 2 == 0:
            return "dns"
        return "file" if stamp % 2 == 0 else "registry"
    return {
        "identity": "auth",
        "email": "auth",
        "cloud": "vulnerability" if (hour or 0) % 5 == 0 else "inventory",
        "network": "network_conn",
        "firewall": "network_conn",
        "third_party": "alert",
    }.get(source, "inventory")


def _transfer(fields: dict) -> tuple:
    order = (
        "bucket_start", "customer_id", "direction", "source_type", "activity", "form_factor", "os_family",
        "device_id", "batch_count", "gb", "scanned_gb", "events", "data_category", "device_type",
        "sensor_version", "ingest_region", "upload_type", "compression", "severity_band", "storage_tier",
        "retention_tier", "integration_vendor", "status", "request_type", "initiator_type", "initiator_role",
        "result_status", "time_range_bucket",
    )
    return tuple(fields.get(name) for name in order)


def _hourly_ingest(day, customer_id, industry, source, gb, events, form, family, device_id, weekday, grain, region, retention_days):
    if gb == 0 and events == 0:
        return []
    heartbeat = gb * Decimal("0.02") if source == "endpoint" else Decimal(0)
    body = gb - heartbeat
    if grain == "daily":
        weights = [Decimal(1)]
        hours = [None]
    else:
        weights = source_hour_weights(source, industry, weekday) if source != "endpoint" else hour_weights(industry, form or "laptop", weekday)
        hours = list(range(24))
    gb_parts = spread(body, weights)
    event_parts = spread(Decimal(events), weights)
    rows = []
    stamp = _crc(f"cat|{customer_id}|{source}|{day}|{form}|{family}")
    version = "1.6.2" if family in {None, "windows", "macos"} else "1.5.4"
    for hour, part, event_part in zip(hours, gb_parts, event_parts):
        if part == 0 and event_part == 0:
            continue
        bucket = day if hour is None else f"{day}T{hour:02d}"
        kind = "realtime_stream" if form == "server" else "batch"
        if stamp % 47 == (hour or 0):
            kind = "retry"
        elif stamp % 67 == (hour or 0):
            kind = "backfill"
        compression = "none" if source != "endpoint" and stamp % 11 == 0 else ("zstd" if version == "1.6.2" else "gzip")
        category = category_for(source, hour, stamp)
        severity = "info" if category in {"heartbeat", "inventory"} else ("low" if stamp % 5 else "medium")
        if category == "alert":
            severity = "critical" if stamp % 5 == 0 else "high"
        status = "success"
        if stamp % 53 == (hour or 0):
            status = "partial"
        elif stamp % 71 == (hour or 0):
            status = "throttled"
        elif stamp % 89 == (hour or 0):
            status = "failed"
        tier = "warm" if kind == "backfill" else "hot"
        rows.append(_transfer({
            "bucket_start": bucket,
            "customer_id": customer_id,
            "direction": "ingest",
            "source_type": source,
            "activity": "upload",
            "form_factor": form,
            "os_family": family,
            "device_id": device_id or None,
            "batch_count": batch_count(source, form, 12 if hour is None else hour, weekday),
            "gb": _text(part),
            "scanned_gb": "0",
            "events": int(event_part),
            "data_category": category,
            "device_type": device_type_for(form, family, industry, stamp),
            "sensor_version": version if source == "endpoint" else None,
            "ingest_region": ingest_region(region),
            "upload_type": kind,
            "compression": compression,
            "severity_band": severity,
            "storage_tier": tier,
            "retention_tier": retention_label(retention_days),
            "integration_vendor": VENDOR.get(source),
            "status": status,
        }))
    if heartbeat > 0:
        rows.append(_transfer({
            "bucket_start": f"{day}T00" if grain != "daily" else day,
            "customer_id": customer_id,
            "direction": "ingest",
            "source_type": source,
            "activity": "upload",
            "form_factor": form,
            "os_family": family,
            "device_id": device_id or None,
            "batch_count": 24 if grain != "daily" else 1,
            "gb": _text(heartbeat),
            "scanned_gb": "0",
            "events": max(1, int(events * Decimal("0.01"))),
            "data_category": "heartbeat",
            "device_type": device_type_for(form, family, industry, stamp),
            "sensor_version": version,
            "ingest_region": ingest_region(region),
            "upload_type": "batch",
            "compression": "none",
            "severity_band": "info",
            "storage_tier": "hot",
            "retention_tier": retention_label(retention_days),
            "integration_vendor": VENDOR.get(source),
            "status": "success",
        }))
    return rows


def _time_range(activity: str, stamp: int) -> str:
    if activity in {"hunt", "timeline"}:
        return "90d+" if stamp % 5 == 0 else ("30d" if stamp % 2 == 0 else "7d")
    if activity == "export":
        return "7d" if stamp % 2 == 0 else "24h"
    if activity == "search":
        return "24h" if stamp % 3 == 0 else "1h"
    if activity == "api":
        return "1h"
    return "30d"


def _tier_for_range(time_range: str) -> str:
    return {"1h": "hot", "24h": "hot", "7d": "warm", "30d": "cold", "90d+": "archive"}[time_range]


def _query_category(activity: str, stamp: int) -> str:
    if activity in {"hunt", "timeline"}:
        return "process" if stamp % 2 == 0 else "network_conn"
    if activity == "search":
        return ("dns", "auth", "file", "process")[stamp % 4]
    if activity == "api":
        return "inventory" if stamp % 2 == 0 else "alert"
    return "alert"


def _initiator(activity: str, msp_id: str | None) -> tuple[str, str, str]:
    if activity == "report":
        return "scheduled_job", "Scheduler", "scheduler"
    if activity == "api":
        return "api_client", "API client", "api-client"
    if activity == "timeline":
        return "automation", "Automation", "automation"
    if msp_id:
        actor = "msp-owen" if msp_id == "hearthstone" else "msp-ada"
        return "msp_analyst", "MSP Analyst", actor
    if activity == "hunt":
        return "analyst", "Threat Hunter", "hunt-elena"
    return "analyst", "SOC Analyst", "t2-noah"


def _egress_transfers(customer, day, stored, relationships, assumptions):
    weekday = date.fromisoformat(day).weekday() < 5
    counts = egress_counts(customer["industry"], weekday)
    msp_id = _operating_msp(relationships, customer["customer_id"], day)
    produced = []
    for activity, count in counts.items():
        low, high = SCAN_GB[activity]
        for index in range(count):
            stamp = _crc(f"eg|{customer['customer_id']}|{day}|{activity}|{index}")
            time_range = _time_range(activity, stamp)
            tier = _tier_for_range(time_range)
            category = _query_category(activity, stamp)
            scanned = low + (high - low) * Decimal(stamp % 1000) / Decimal(1000)
            scanned *= RANGE_SIZE[time_range] * CATEGORY_SIZE.get(category, Decimal(1))
            if stored > 0:
                scanned = min(scanned, stored)
            downloaded = (scanned * EGRESS_FRACTION[activity]).quantize(Decimal("0.0001"))
            scanned = scanned.quantize(Decimal("0.0001"))
            hour = 6 if activity == "report" else 8 + (stamp % 10)
            bucket = day if assumptions.lake_grain == "daily" else f"{day}T{hour:02d}"
            initiator_type, initiator_role, actor = _initiator(activity, msp_id)
            result = "success" if stamp % 17 else ("partial" if stamp % 2 == 0 else "empty")
            transfer = _transfer({
                "bucket_start": bucket,
                "customer_id": customer["customer_id"],
                "direction": "egress",
                "source_type": "lake",
                "activity": activity,
                "batch_count": 1,
                "gb": _text(downloaded, "0.0001"),
                "scanned_gb": _text(scanned, "0.0001"),
                "events": 0,
                "data_category": category,
                "storage_tier": tier,
                "request_type": REQUEST_TYPE[activity],
                "initiator_type": initiator_type,
                "initiator_role": initiator_role,
                "result_status": result,
                "time_range_bucket": time_range,
            })
            query_cost_usd = scanned * assumptions.query_usd_per_gb * TIER_COST[tier]
            query = None
            if activity in {"search", "hunt", "timeline"}:
                text = {
                    "hunt": "Hunt across the retained window.",
                    "timeline": "Investigation timeline for one host.",
                    "search": "Search the hot tier.",
                }[activity]
                query = {
                    "query_id": f"qry-{customer['customer_id']}-{day}-{activity}-{index}",
                    "queried_at": f"{day}T{hour:02d}:{(stamp // 7) % 60:02d}:00Z",
                    "customer_id": customer["customer_id"],
                    "actor": actor,
                    "query_type": activity if activity != "timeline" else "hunt",
                    "query_text": text,
                    "scanned_gb": _text(scanned, "0.0001"),
                    "result_rows": 0 if result == "empty" else stamp % 30,
                    "duration_ms": 80 + stamp % 2000,
                    "cost_usd": _money(query_cost_usd),
                    "origin": "simulated",
                    "request_type": REQUEST_TYPE[activity],
                    "initiator_type": initiator_type,
                    "initiator_role": initiator_role,
                    "data_category": category,
                    "storage_tier": tier,
                    "result_status": result,
                    "time_range_bucket": time_range,
                }
            produced.append((
                transfer,
                query_cost_usd,
                downloaded * assumptions.egress_usd_per_gb,
                query,
            ))
    return produced


def write_datalake(conn, start: date, end: date) -> None:
    """Build the lake from sensor uploads already stored for this window."""
    assumptions = load_assumptions()
    customers = {row["customer_id"]: dict(row) for row in conn.execute("SELECT * FROM customers")}
    contracts = [dict(row) for row in conn.execute("SELECT * FROM contracts")]
    changes = [dict(row) for row in conn.execute("SELECT * FROM contract_seat_changes")]
    relationships = [dict(row) for row in conn.execute("SELECT * FROM customer_msp_relationships")]
    device_days = conn.execute(
        "SELECT COUNT(*) AS n FROM device_daily_uploads WHERE upload_date >= ? AND upload_date <= ?",
        (start.isoformat(), end.isoformat()),
    ).fetchone()["n"]
    buckets = 24 if assumptions.lake_grain != "daily" else 1
    detail = resolve_detail(assumptions.lake_detail, int(device_days) * buckets, assumptions.lake_max_transfer_rows)
    class_rows = []
    if detail == "device":
        class_rows = conn.execute(
            """
            SELECT u.upload_date, u.customer_id, u.device_id, d.form_factor, d.os,
                   SUM(u.bytes_uploaded) AS bytes, SUM(u.event_count) AS events
            FROM device_daily_uploads u
            JOIN devices d ON d.device_id = u.device_id
            WHERE u.upload_date >= ? AND u.upload_date <= ?
            GROUP BY u.upload_date, u.customer_id, u.device_id
            """,
            (start.isoformat(), end.isoformat()),
        ).fetchall()
    elif detail == "class":
        class_rows = conn.execute(
            """
            SELECT u.upload_date, u.customer_id, '' AS device_id, d.form_factor, d.os,
                   SUM(u.bytes_uploaded) AS bytes, SUM(u.event_count) AS events
            FROM device_daily_uploads u
            JOIN devices d ON d.device_id = u.device_id
            WHERE u.upload_date >= ? AND u.upload_date <= ?
            GROUP BY u.upload_date, u.customer_id, d.form_factor, d.os
            """,
            (start.isoformat(), end.isoformat()),
        ).fetchall()
    if not class_rows:
        detail = "source"
    endpoint = {}
    for row in class_rows:
        key = (row["upload_date"], row["customer_id"])
        nbytes, events = endpoint.get(key, (0, 0))
        endpoint[key] = (nbytes + int(row["bytes"]), events + int(row["events"]))
    if detail == "source":
        for row in conn.execute(
            """
            SELECT upload_date, customer_id, SUM(bytes_uploaded) AS bytes, SUM(event_count) AS events
            FROM device_daily_uploads
            WHERE upload_date >= ? AND upload_date <= ?
            GROUP BY upload_date, customer_id
            """,
            (start.isoformat(), end.isoformat()),
        ):
            endpoint[(row["upload_date"], row["customer_id"])] = (int(row["bytes"]), int(row["events"]))
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor.isoformat())
        cursor += timedelta(days=1)
    classes: dict[tuple[str, str], list] = {}
    for row in class_rows:
        classes.setdefault((row["upload_date"], row["customer_id"]), []).append(row)
    totals: dict[str, list[Decimal]] = {customer_id: [] for customer_id in customers}
    ingest_rows = []
    transfer_rows = []
    day_events: dict[tuple[str, str], int] = {}
    for day in days:
        weekday = date.fromisoformat(day).weekday() < 5
        for customer_id, customer in customers.items():
            nbytes, endpoint_events = endpoint.get((day, customer_id), (0, 0))
            endpoint_gb = gb_from_bytes(nbytes)
            day_total = Decimal(0)
            event_total = 0
            grouped: dict[str, list] = {}
            for source_type, gb, events, form, family, device_id in _ingest_pieces(
                classes.get((day, customer_id), []), detail, endpoint_gb, endpoint_events, customer["industry"], customer_id, day
            ):
                bucket = grouped.setdefault(source_type, [Decimal(0), 0])
                bucket[0] += gb
                bucket[1] += events
                day_total += gb
                event_total += events
                transfer_rows.extend(
                    _hourly_ingest(
                        day, customer_id, customer["industry"], source_type, gb, events,
                        form, family, device_id, weekday, assumptions.lake_grain,
                        customer["region"], entitlement_for(customer, contracts, changes, day)["retention_days"],
                    )
                )
            for source_type, (gb, events) in grouped.items():
                if gb == 0 and events == 0:
                    continue
                ingest_rows.append((day, customer_id, source_type, _text(gb), events))
            totals[customer_id].append(day_total)
            day_events[(day, customer_id)] = event_total
    storage_rows = []
    entitlements = {}
    query_rows = []
    for index, day in enumerate(days):
        for customer_id, customer in customers.items():
            grant = entitlement_for(customer, contracts, changes, day)
            entitlements[customer_id] = grant
            hot, cold = stored_gb(totals[customer_id], index, grant["hot_days"], grant["retention_days"])
            gb = totals[customer_id][index]
            events = day_events[(day, customer_id)]
            extra = overage_gb(gb, grant["allowance_gb"])
            ingest_cost, storage_cost, _compute = variable_costs(
                gb, events, hot, cold, int(day[:4]), int(day[5:7]), assumptions
            )
            overage_revenue = extra * grant["overage_usd_per_gb"]
            addon_daily = Decimal(0)
            if grant["addon_usd_per_seat_month"] > 0 and grant["seats"] > 0:
                addon_daily = grant["addon_usd_per_seat_month"] * Decimal(grant["seats"]) / Decimal(30)
            storage_rows.append({
                "usage_date": day,
                "customer_id": customer_id,
                "retention_days": grant["retention_days"],
                "hot_days": grant["hot_days"],
                "gb_ingested": gb,
                "gb_hot": hot,
                "gb_cold": cold,
                "gb_stored": hot + cold,
                "events": events,
                "allowance_gb": grant["allowance_gb"],
                "overage_gb": extra,
                "ingest_cost": ingest_cost,
                "storage_cost": storage_cost,
                "query_cost": Decimal(0),
                "egress_cost": Decimal(0),
                "overage_revenue": overage_revenue + addon_daily,
            })
            for egress in _egress_transfers(customer, day, hot + cold, relationships, assumptions):
                transfer_rows.append(egress[0])
                storage_rows[-1]["query_cost"] += egress[1]
                storage_rows[-1]["egress_cost"] += egress[2]
                if egress[3] is not None:
                    query_rows.append(egress[3])
    conn.execute("DROP TABLE IF EXISTS datalake_transfers")
    conn.execute("DROP TABLE IF EXISTS datalake_manifest")
    conn.execute("DROP TABLE IF EXISTS datalake_queries")
    conn.execute("DROP TABLE IF EXISTS datalake_storage_daily")
    conn.execute("DROP TABLE IF EXISTS datalake_daily_ingest")
    conn.execute("DROP TABLE IF EXISTS datalake_entitlements")
    conn.execute("DROP TABLE IF EXISTS datalake_sources")
    conn.executescript(SCHEMA)
    conn.execute("DELETE FROM datalake_queries")
    conn.execute("DELETE FROM datalake_storage_daily")
    conn.execute("DELETE FROM datalake_daily_ingest")
    conn.execute("DELETE FROM datalake_entitlements")
    conn.execute("DELETE FROM datalake_sources")
    conn.executemany(
        """
        INSERT INTO datalake_sources (source_id, customer_id, source_type, name, description)
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (f"{customer_id}:{source_type}", customer_id, source_type, name, description)
            for customer_id in customers
            for source_type, name, description in SOURCES
        ],
    )
    conn.executemany(
        """
        INSERT INTO datalake_entitlements (
            customer_id, contract_id, plan, base_retention_days, addon_retention_days, retention_days,
            hot_days, addon_usd_per_seat_month, allowance_gb_per_seat_day, overage_usd_per_gb
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                customer_id,
                grant["contract_id"],
                grant["plan"],
                grant["base_retention_days"],
                grant["addon_retention_days"],
                grant["retention_days"],
                grant["hot_days"],
                _money(grant["addon_usd_per_seat_month"]),
                _text(grant["allowance_gb_per_seat_day"], "0.0001"),
                _money(grant["overage_usd_per_gb"]),
            )
            for customer_id, grant in entitlements.items()
        ],
    )
    conn.executemany(
        """
        INSERT INTO datalake_daily_ingest (usage_date, customer_id, source_type, gb_ingested, events)
        VALUES (?, ?, ?, ?, ?)
        """,
        ingest_rows,
    )
    conn.executemany(
        """
        INSERT INTO datalake_storage_daily (
            usage_date, customer_id, retention_days, hot_days, gb_ingested, gb_hot, gb_cold, gb_stored,
            events, allowance_gb, overage_gb, ingest_cost, storage_cost, query_cost, egress_cost, overage_revenue
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                row["usage_date"], row["customer_id"], row["retention_days"], row["hot_days"],
                _text(row["gb_ingested"]), _text(row["gb_hot"]), _text(row["gb_cold"]), _text(row["gb_stored"]),
                row["events"], _text(row["allowance_gb"]), _text(row["overage_gb"]),
                _money(row["ingest_cost"]), _money(row["storage_cost"]), _money(row["query_cost"]),
                _money(row["egress_cost"]), _money(row["overage_revenue"]),
            )
            for row in storage_rows
        ],
    )
    for offset in range(0, len(transfer_rows), 5000):
        conn.executemany(
            """
            INSERT INTO datalake_transfers (
                bucket_start, customer_id, direction, source_type, activity, form_factor, os_family,
                device_id, batch_count, gb, scanned_gb, events, data_category, device_type, sensor_version,
                ingest_region, upload_type, compression, severity_band, storage_tier, retention_tier,
                integration_vendor, status, request_type, initiator_type, initiator_role, result_status,
                time_range_bucket
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            transfer_rows[offset : offset + 5000],
        )
    conn.execute(
        """
        INSERT INTO datalake_manifest (id, grain, detail, transfer_rows, note)
        VALUES (1, ?, ?, ?, ?)
        """,
        (assumptions.lake_grain, detail, len(transfer_rows), METADATA_NOTE),
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lake_transfers_category ON datalake_transfers(data_category)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lake_transfers_tier ON datalake_transfers(storage_tier)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lake_transfers_request ON datalake_transfers(request_type)")
    if query_rows:
        conn.executemany(
            """
            INSERT INTO datalake_queries (
                query_id, queried_at, customer_id, actor, query_type, query_text, scanned_gb,
                result_rows, duration_ms, cost_usd, origin, request_type, initiator_type, initiator_role,
                data_category, storage_tier, result_status, time_range_bucket
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["query_id"], row["queried_at"], row["customer_id"], row["actor"], row["query_type"],
                    row["query_text"], row["scanned_gb"], row["result_rows"], row["duration_ms"],
                    row["cost_usd"], row["origin"], row.get("request_type"), row.get("initiator_type"),
                    row.get("initiator_role"), row.get("data_category"), row.get("storage_tier"),
                    row.get("result_status"), row.get("time_range_bucket"),
                )
                for row in query_rows
            ],
        )


def _operating_msp(relationships: list[dict], customer_id: str, day: str) -> str | None:
    chosen = None
    for row in relationships:
        if row["customer_id"] != customer_id or row["relationship_type"] == "resale_only":
            continue
        if row["start_date"] <= day and (row["end_date"] is None or row["end_date"] > day):
            chosen = row["msp_id"]
    return chosen


def _simulated_queries(customer: dict, day: str, hot_gb: Decimal, stored_gb_value: Decimal, relationships: list[dict], assumptions) -> list[dict]:
    if stored_gb_value <= 0:
        return []
    industry = customer["industry"]
    cadence = {
        "Hospital": 2,
        "MSSP": 2,
        "Energy": 3,
        "Banking": 3,
        "University": 8,
        "Legal": 7,
    }.get(industry, 4)
    stamp = _crc(f"qry|{customer['customer_id']}|{day}")
    rows = []
    if stamp % cadence == 0:
        rows.append(_query_row(customer, day, "search", hot_gb, stored_gb_value, relationships, assumptions, stamp))
    if stamp % (cadence + 3) == 0:
        rows.append(_query_row(customer, day, "hunt", hot_gb, stored_gb_value, relationships, assumptions, stamp + 1))
    return [row for row in rows if row is not None]


def _query_row(customer, day, query_type, hot_gb, stored_gb_value, relationships, assumptions, stamp) -> dict:
    msp_id = _operating_msp(relationships, customer["customer_id"], day)
    if query_type == "hunt":
        actor = "msp-owen" if msp_id == "hearthstone" else ("msp-ada" if msp_id == "northwatch" else "hunt-elena")
        fraction = Decimal("0.08")
        cap = Decimal("180")
        text = "Rare signed binary spawning a shell across the retained window."
        duration = 800 + (stamp % 2400)
    else:
        actor = "msp-owen" if msp_id == "hearthstone" else "t2-noah"
        fraction = Decimal("0.015")
        cap = Decimal("25")
        text = "Parent process is a script host with an outbound connection."
        duration = 40 + (stamp % 400)
    scanned = min(stored_gb_value * fraction, cap)
    if scanned < Decimal("0.05"):
        scanned = Decimal("0.05")
    cost = query_cost(scanned, assumptions.query_usd_per_gb)
    return {
        "query_id": f"qry-{customer['customer_id']}-{day}-{query_type}-{stamp % 10000}",
        "queried_at": f"{day}T{8 + (stamp % 10):02d}:{(stamp // 5) % 60:02d}:00Z",
        "customer_id": customer["customer_id"],
        "actor": actor,
        "query_type": query_type,
        "query_text": text,
        "scanned_gb": _text(scanned, "0.0001"),
        "result_rows": stamp % 36,
        "duration_ms": duration,
        "cost_usd": _money(cost),
        "origin": "simulated",
    }


def record_query(conn, customer_id: str, actor: str, query_type: str, query_text: str, origin: str) -> dict:
    """Append one simulated search or hunt. The text is stored, not executed."""
    assumptions = load_assumptions()
    latest = conn.execute(
        """
        SELECT gb_hot, gb_stored FROM datalake_storage_daily
        WHERE customer_id = ? ORDER BY usage_date DESC LIMIT 1
        """,
        (customer_id,),
    ).fetchone()
    hot = Decimal(latest["gb_hot"]) if latest else Decimal("1")
    stored = Decimal(latest["gb_stored"]) if latest else Decimal("1")
    stamp = _crc(f"live|{customer_id}|{actor}|{query_text}|{query_type}")
    if query_type == "hunt":
        scanned = min(stored * Decimal("0.08"), Decimal("180"))
        duration = 900 + stamp % 2000
    else:
        scanned = min(max(hot, Decimal("1")) * Decimal("0.015"), Decimal("25"))
        duration = 50 + stamp % 350
    if scanned < Decimal("0.05"):
        scanned = Decimal("0.05")
    time_range = "24h" if query_type == "hunt" else "1h"
    tier = _tier_for_range(time_range)
    category = "process" if query_type == "hunt" else "dns"
    scanned *= RANGE_SIZE[time_range] * CATEGORY_SIZE.get(category, Decimal(1))
    cost = query_cost(scanned, assumptions.query_usd_per_gb) * TIER_COST[tier]
    from datetime import datetime, timezone
    import uuid

    queried_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    query_id = f"qry-{uuid.uuid4().hex[:16]}"
    row = {
        "query_id": query_id,
        "queried_at": queried_at,
        "customer_id": customer_id,
        "actor": actor,
        "query_type": query_type,
        "query_text": query_text[:200],
        "scanned_gb": _text(scanned, "0.0001"),
        "result_rows": stamp % 40,
        "duration_ms": duration,
        "cost_usd": _money(cost),
        "origin": origin,
        "request_type": REQUEST_TYPE.get(query_type, query_type),
        "initiator_type": "msp_analyst" if actor.startswith("msp-") else "analyst",
        "initiator_role": "MSP Analyst" if actor.startswith("msp-") else "SOC Analyst",
        "data_category": category,
        "storage_tier": tier,
        "result_status": "success",
        "time_range_bucket": time_range,
    }
    conn.execute(
        """
        INSERT INTO datalake_queries (
            query_id, queried_at, customer_id, actor, query_type, query_text, scanned_gb,
            result_rows, duration_ms, cost_usd, origin, request_type, initiator_type, initiator_role,
            data_category, storage_tier, result_status, time_range_bucket
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["query_id"], row["queried_at"], row["customer_id"], row["actor"], row["query_type"],
            row["query_text"], row["scanned_gb"], row["result_rows"], row["duration_ms"],
            row["cost_usd"], row["origin"], row["request_type"], row["initiator_type"],
            row["initiator_role"], row["data_category"], row["storage_tier"], row["result_status"],
            row["time_range_bucket"],
        ),
    )
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'datalake_transfers'").fetchone():
        downloaded = (scanned * EGRESS_FRACTION.get(query_type, Decimal("0.05"))).quantize(Decimal("0.0001"))
        conn.execute(
            """
            INSERT INTO datalake_transfers (
                bucket_start, customer_id, direction, source_type, activity, form_factor, os_family,
                device_id, batch_count, gb, scanned_gb, events, data_category, storage_tier, request_type,
                initiator_type, initiator_role, result_status, time_range_bucket
            ) VALUES (?, ?, 'egress', 'lake', ?, NULL, NULL, NULL, 1, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                queried_at[:13], customer_id, query_type, _text(downloaded, "0.0001"), row["scanned_gb"],
                category, tier, row["request_type"], row["initiator_type"], row["initiator_role"],
                "success", time_range,
            ),
        )
    return row


def lake_report(conn, customer_id: str | None = None) -> dict:
    entitlements = [dict(row) for row in conn.execute("SELECT * FROM datalake_entitlements ORDER BY customer_id")]
    if customer_id:
        entitlements = [row for row in entitlements if row["customer_id"] == customer_id]
    names = {row["customer_id"]: row["name"] for row in conn.execute("SELECT customer_id, name FROM customers")}
    chosen = customer_id or (entitlements[0]["customer_id"] if entitlements else None)
    sources = []
    storage = []
    queries = []
    if chosen:
        sources = []
        for row in conn.execute(
            """
            SELECT source_type, SUM(CAST(gb_ingested AS REAL)) AS gb_ingested, SUM(events) AS events
            FROM datalake_daily_ingest
            WHERE customer_id = ?
            GROUP BY source_type
            ORDER BY source_type
            """,
            (chosen,),
        ):
            item = dict(row)
            item["gb_ingested"] = f"{Decimal(str(item['gb_ingested'] or 0)).quantize(Decimal('0.0001'))}"
            sources.append(item)
        storage = [dict(row) for row in conn.execute(
            """
            SELECT * FROM datalake_storage_daily
            WHERE customer_id = ? ORDER BY usage_date
            """,
            (chosen,),
        )]
        queries = [dict(row) for row in conn.execute(
            """
            SELECT * FROM datalake_queries
            WHERE customer_id = ? ORDER BY queried_at DESC LIMIT 12
            """,
            (chosen,),
        )]
    labels = []
    egress = []
    manifest = None
    if chosen and conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'datalake_transfers'").fetchone():
        for row in conn.execute(
            """
            SELECT activity, COUNT(*) AS pulls, SUM(CAST(gb AS REAL)) AS gb, SUM(CAST(scanned_gb AS REAL)) AS scanned_gb
            FROM datalake_transfers
            WHERE customer_id = ? AND direction = 'egress'
            GROUP BY activity
            ORDER BY activity
            """,
            (chosen,),
        ):
            item = dict(row)
            item["gb"] = f"{Decimal(str(item['gb'] or 0)).quantize(Decimal('0.0001'))}"
            item["scanned_gb"] = f"{Decimal(str(item['scanned_gb'] or 0)).quantize(Decimal('0.0001'))}"
            egress.append(item)
        for row in conn.execute(
            """
            SELECT data_category,
                   ROUND(SUM(CAST(gb AS REAL)), 1) AS gb,
                   COUNT(*) AS batches
            FROM datalake_transfers
            WHERE customer_id = ? AND direction = 'ingest'
            GROUP BY data_category
            ORDER BY gb DESC
            """,
            (chosen,),
        ):
            item = dict(row)
            item["gb"] = f"{float(item['gb'] or 0):,.1f}"
            item["batches"] = f"{int(item['batches']):,}"
            labels.append(item)
    found = conn.execute("SELECT * FROM sqlite_master WHERE name = 'datalake_manifest'").fetchone()
    if found:
        manifest = conn.execute("SELECT grain, detail, transfer_rows, note FROM datalake_manifest WHERE id = 1").fetchone()
        manifest = dict(manifest) if manifest else None
    for row in entitlements:
        row["name"] = names.get(row["customer_id"], row["customer_id"])
    return {
        "entitlements": entitlements,
        "customer_id": chosen,
        "sources": sources,
        "storage": storage[-30:],
        "queries": queries,
        "egress": egress,
        "labels": labels,
        "manifest": manifest,
    }


def lake_totals(conn) -> dict[tuple[str, str], dict]:
    """Per customer-day ingest, storage, query cost, and usage revenue from the lake."""
    try:
        rows = conn.execute("SELECT * FROM datalake_storage_daily").fetchall()
    except Exception:
        return {}
    totals = {}
    for row in rows:
        totals[(row["usage_date"], row["customer_id"])] = {
            "gb": Decimal(row["gb_ingested"]),
            "events": int(row["events"]),
            "hot": Decimal(row["gb_hot"]),
            "cold": Decimal(row["gb_cold"]),
            "query_cost": Decimal(row["query_cost"]) + Decimal(row["egress_cost"]),
            "usage_revenue": Decimal(row["overage_revenue"]),
        }
    return totals
