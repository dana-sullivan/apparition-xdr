"""Unit economics for the simulated XDR book.

COGS is computed from device uploads plus the rates in config/unit_economics.toml.
Revenue is Apparition's recognized contract revenue, not the MSP's marked-up resale.
Nothing in this module contacts a network.
"""

from __future__ import annotations

import calendar
import tomllib
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from apparition.contracts import money, to_usd

CENT = Decimal("0.01")
BASIS = Decimal("0.0001")
ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "unit_economics.toml"
YEAR_DAYS = Decimal(365)

SCHEMA = """
CREATE TABLE IF NOT EXISTS cost_assumptions (
    assumption_key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    unit TEXT NOT NULL,
    note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_cogs (
    usage_date TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    msp_id TEXT,
    devices_active INTEGER NOT NULL,
    gb_ingested TEXT NOT NULL,
    gb_stored TEXT NOT NULL,
    events INTEGER NOT NULL,
    ingest_cost TEXT NOT NULL,
    storage_cost TEXT NOT NULL,
    compute_cost TEXT NOT NULL,
    allocated_cost TEXT NOT NULL,
    total_cogs TEXT NOT NULL,
    PRIMARY KEY (usage_date, customer_id)
);
CREATE INDEX IF NOT EXISTS idx_daily_cogs_customer ON daily_cogs(customer_id, usage_date);
CREATE INDEX IF NOT EXISTS idx_daily_cogs_msp ON daily_cogs(msp_id, usage_date);
CREATE TABLE IF NOT EXISTS monthly_unit_economics (
    month TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    msp_id TEXT,
    channel TEXT NOT NULL,
    industry TEXT NOT NULL,
    region TEXT NOT NULL,
    plan TEXT NOT NULL,
    days INTEGER NOT NULL,
    device_days INTEGER NOT NULL,
    avg_active_devices TEXT NOT NULL,
    gb_ingested TEXT NOT NULL,
    events INTEGER NOT NULL,
    ingest_cost TEXT NOT NULL,
    storage_cost TEXT NOT NULL,
    compute_cost TEXT NOT NULL,
    allocated_cost TEXT NOT NULL,
    total_cogs TEXT NOT NULL,
    recognized_revenue TEXT NOT NULL,
    gross_margin TEXT NOT NULL,
    gross_margin_pct TEXT,
    cogs_per_active_device TEXT,
    revenue_per_active_device TEXT,
    PRIMARY KEY (month, customer_id, channel)
);
CREATE TABLE IF NOT EXISTS monthly_customer_arr (
    month TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    arr TEXT NOT NULL,
    PRIMARY KEY (month, customer_id)
);
CREATE TABLE IF NOT EXISTS monthly_arr_bridge (
    month TEXT PRIMARY KEY,
    starting_arr TEXT NOT NULL,
    new_arr TEXT NOT NULL,
    expansion_arr TEXT NOT NULL,
    contraction_arr TEXT NOT NULL,
    churned_arr TEXT NOT NULL,
    ending_arr TEXT NOT NULL,
    nrr TEXT,
    grr TEXT,
    starting_logos INTEGER NOT NULL,
    new_logos INTEGER NOT NULL,
    churned_logos INTEGER NOT NULL,
    ending_logos INTEGER NOT NULL,
    logo_churn TEXT
);
"""


@dataclass(frozen=True)
class Assumptions:
    ingest_usd_per_gb: Decimal
    hot_storage_usd_per_gb_month: Decimal
    cold_storage_usd_per_gb_month: Decimal
    compute_usd_per_million_events: Decimal
    support_monthly: Decimal
    soc_tooling_monthly: Decimal
    threat_intel_monthly: Decimal
    support_by_customer: Decimal
    support_by_device: Decimal
    laptop_megabytes: Decimal
    server_megabytes: Decimal
    laptop_events_per_megabyte: Decimal
    server_events_per_megabyte: Decimal
    jitter: Decimal
    os_multiplier: dict[str, Decimal]
    industry_multiplier: dict[str, Decimal]
    retention: dict[str, tuple[int, int]]
    query_usd_per_gb: Decimal
    overage_usd_per_gb: Decimal
    retention_addon_usd_per_seat_month: Decimal
    hot_addon_usd_per_seat_month: Decimal
    allowance_gb_per_seat_day: dict[str, Decimal]
    egress_usd_per_gb: Decimal
    lake_grain: str
    lake_detail: str
    lake_max_transfer_rows: int

    def retention_for(self, plan: str) -> tuple[int, int]:
        return self.retention.get(plan, self.retention["business"])


_CACHE: Assumptions | None = None


def load_assumptions(path: Path | None = None) -> Assumptions:
    global _CACHE
    source = path or CONFIG_PATH
    if path is None and _CACHE is not None:
        return _CACHE
    with source.open("rb") as handle:
        raw = tomllib.load(handle)
    rates = raw["rates"]
    fixed = raw["fixed_monthly_usd"]
    allocation = raw["allocation"]
    volume = raw["volume"]
    support_logo = Decimal(allocation["support_by_customer"])
    support_device = Decimal(allocation["support_by_device"])
    if support_logo + support_device != 1:
        raise ValueError("support allocation weights must sum to 1")
    assumptions = Assumptions(
        ingest_usd_per_gb=Decimal(rates["ingest_usd_per_gb"]),
        hot_storage_usd_per_gb_month=Decimal(rates["hot_storage_usd_per_gb_month"]),
        cold_storage_usd_per_gb_month=Decimal(rates["cold_storage_usd_per_gb_month"]),
        compute_usd_per_million_events=Decimal(rates["compute_usd_per_million_events"]),
        support_monthly=Decimal(fixed["support"]),
        soc_tooling_monthly=Decimal(fixed["soc_tooling"]),
        threat_intel_monthly=Decimal(fixed["threat_intel"]),
        support_by_customer=support_logo,
        support_by_device=support_device,
        laptop_megabytes=Decimal(volume["laptop_megabytes"]),
        server_megabytes=Decimal(volume["server_megabytes"]),
        laptop_events_per_megabyte=Decimal(volume["laptop_events_per_megabyte"]),
        server_events_per_megabyte=Decimal(volume["server_events_per_megabyte"]),
        jitter=Decimal(volume["jitter"]),
        os_multiplier={key: Decimal(value) for key, value in raw["os_multiplier"].items()},
        industry_multiplier={key: Decimal(value) for key, value in raw["industry_multiplier"].items()},
        retention={
            plan: (int(block["hot_days"]), int(block["total_days"]))
            for plan, block in raw["retention"].items()
        },
        query_usd_per_gb=Decimal(raw["datalake"]["query_usd_per_gb"]),
        overage_usd_per_gb=Decimal(raw["datalake"]["overage_usd_per_gb"]),
        retention_addon_usd_per_seat_month=Decimal(raw["datalake"]["retention_addon_usd_per_seat_month"]),
        hot_addon_usd_per_seat_month=Decimal(raw["datalake"]["hot_addon_usd_per_seat_month"]),
        allowance_gb_per_seat_day={
            plan: Decimal(value) for plan, value in raw["datalake"]["allowance_gb_per_seat_day"].items()
        },
        egress_usd_per_gb=Decimal(raw["datalake"]["egress_usd_per_gb"]),
        lake_grain=str(raw["datalake"].get("grain", "hourly")),
        lake_detail=str(raw["datalake"].get("detail", "class")),
        lake_max_transfer_rows=int(raw["datalake"].get("max_transfer_rows", 800000)),
    )
    if path is None:
        _CACHE = assumptions
    return assumptions


def telemetry_volume(os_name: str, form_factor: str, industry: str, jitter_key: int, assumptions: Assumptions | None = None) -> tuple[int, int]:
    """Bytes and events for one uploading device. Jitter is deterministic from jitter_key."""
    rates = assumptions or load_assumptions()
    base = rates.server_megabytes if form_factor == "server" else rates.laptop_megabytes
    events_per = rates.server_events_per_megabyte if form_factor == "server" else rates.laptop_events_per_megabyte
    megabytes = base * rates.industry_multiplier.get(industry, Decimal(1)) * rates.os_multiplier.get(os_name, Decimal(1))
    swing = (Decimal(jitter_key % 1000) - Decimal(500)) / Decimal(500)
    megabytes *= Decimal(1) + swing * rates.jitter
    if megabytes < 0:
        megabytes = Decimal(0)
    nbytes = int(megabytes * Decimal(1_000_000))
    events = max(1, int(megabytes * events_per))
    return nbytes, events


def gb_from_bytes(nbytes: int) -> Decimal:
    return Decimal(nbytes) / Decimal(1_000_000_000)


def stored_gb(daily_gb: list[Decimal], index: int, hot_days: int, total_days: int) -> tuple[Decimal, Decimal]:
    """Hot and cold gigabytes still retained at the end of daily_gb[index]."""
    total_start = max(0, index - total_days + 1)
    hot_start = max(0, index - min(hot_days, total_days) + 1)
    total = sum(daily_gb[total_start : index + 1], Decimal(0))
    hot = sum(daily_gb[hot_start : index + 1], Decimal(0))
    cold = total - hot
    if cold < 0:
        cold = Decimal(0)
    return hot, cold


def storage_cost(hot_gb: Decimal, cold_gb: Decimal, year: int, month: int, assumptions: Assumptions | None = None) -> Decimal:
    rates = assumptions or load_assumptions()
    days = Decimal(calendar.monthrange(year, month)[1])
    monthly = hot_gb * rates.hot_storage_usd_per_gb_month + cold_gb * rates.cold_storage_usd_per_gb_month
    return monthly / days


def variable_costs(gb: Decimal, events: int, hot_gb: Decimal, cold_gb: Decimal, year: int, month: int, assumptions: Assumptions | None = None) -> tuple[Decimal, Decimal, Decimal]:
    rates = assumptions or load_assumptions()
    ingest = gb * rates.ingest_usd_per_gb
    compute = (Decimal(events) / Decimal(1_000_000)) * rates.compute_usd_per_million_events
    storage = storage_cost(hot_gb, cold_gb, year, month, rates)
    return ingest, storage, compute


def allocate_fixed(active: list[tuple[str, int]], year: int, month: int, assumptions: Assumptions | None = None) -> dict[str, Decimal]:
    """Split the daily fixed pools. `active` is (customer_id, devices_active) for tenants that uploaded."""
    rates = assumptions or load_assumptions()
    if not active:
        return {}
    days = Decimal(calendar.monthrange(year, month)[1])
    logos = Decimal(len(active))
    devices = Decimal(sum(count for _customer, count in active))
    support_day = rates.support_monthly / days
    soc_day = rates.soc_tooling_monthly / days
    intel_day = rates.threat_intel_monthly / days
    shares = {}
    for customer_id, count in active:
        device_share = Decimal(count) / devices if devices else Decimal(0)
        shares[customer_id] = (
            intel_day / logos
            + support_day * rates.support_by_customer / logos
            + support_day * rates.support_by_device * device_share
            + soc_day * device_share
        )
    return shares


def gross_margin(revenue: Decimal, cogs: Decimal) -> tuple[Decimal, Decimal | None]:
    margin = revenue - cogs
    if revenue == 0:
        return margin, None
    return margin, (margin / revenue).quantize(BASIS, rounding=ROUND_HALF_UP)


def per_device(amount: Decimal, devices: Decimal) -> Decimal | None:
    if devices <= 0:
        return None
    return (amount / devices).quantize(CENT, rounding=ROUND_HALF_UP)


def arr_bridge(previous: dict[str, Decimal], current: dict[str, Decimal]) -> dict:
    """Point-in-time ARR bridge. Ending equals starting + new + expansion - contraction - churn."""
    identities = set(previous) | set(current)
    starting = new = expansion = contraction = churn = Decimal(0)
    starting_logos = new_logos = churned_logos = ending_logos = 0
    for customer_id in identities:
        before = previous.get(customer_id, Decimal(0))
        after = current.get(customer_id, Decimal(0))
        if before > 0:
            starting += before
            starting_logos += 1
        if after > 0:
            ending_logos += 1
        if before == 0 and after > 0:
            new += after
            new_logos += 1
        elif before > 0 and after == 0:
            churn += before
            churned_logos += 1
        elif after > before:
            expansion += after - before
        elif after < before:
            contraction += before - after
    ending = starting + new + expansion - contraction - churn
    nrr = None if starting == 0 else ((starting + expansion - contraction - churn) / starting).quantize(BASIS, rounding=ROUND_HALF_UP)
    grr = None if starting == 0 else ((starting - contraction - churn) / starting).quantize(BASIS, rounding=ROUND_HALF_UP)
    logo = None if starting_logos == 0 else (Decimal(churned_logos) / Decimal(starting_logos)).quantize(BASIS, rounding=ROUND_HALF_UP)
    return {
        "starting_arr": money(starting),
        "new_arr": money(new),
        "expansion_arr": money(expansion),
        "contraction_arr": money(contraction),
        "churned_arr": money(churn),
        "ending_arr": money(ending),
        "nrr": None if nrr is None else f"{nrr:.4f}",
        "grr": None if grr is None else f"{grr:.4f}",
        "starting_logos": starting_logos,
        "new_logos": new_logos,
        "churned_logos": churned_logos,
        "ending_logos": ending_logos,
        "logo_churn": None if logo is None else f"{logo:.4f}",
    }


def cohort_nrr(history: dict[str, dict[str, Decimal]]) -> list[dict]:
    """NRR of each first-revenue cohort in every later month. Lost logos stay in the base at zero."""
    first: dict[str, str] = {}
    for month in sorted(history):
        for customer_id, arr in history[month].items():
            if arr > 0 and customer_id not in first:
                first[customer_id] = month
    cohorts: dict[str, list[str]] = {}
    for customer_id, month in first.items():
        cohorts.setdefault(month, []).append(customer_id)
    rows = []
    for cohort in sorted(cohorts):
        members = cohorts[cohort]
        base = sum((history.get(cohort, {}).get(customer_id, Decimal(0)) for customer_id in members), Decimal(0))
        for month in sorted(history):
            if month < cohort:
                continue
            current = sum((history[month].get(customer_id, Decimal(0)) for customer_id in members), Decimal(0))
            ratio = None if base == 0 else (current / base).quantize(BASIS, rounding=ROUND_HALF_UP)
            rows.append({
                "cohort": cohort,
                "month": month,
                "logos": len(members),
                "base_arr": money(base),
                "arr": money(current),
                "nrr": None if ratio is None else f"{ratio:.4f}",
            })
    return rows


def _text(value: Decimal, places: str = "0.01") -> str:
    quant = Decimal(places)
    return f"{Decimal(value).quantize(quant, rounding=ROUND_HALF_UP)}"


def _seats_on(contract: dict, changes: list[dict], day: str) -> int:
    applicable = [row for row in changes if row["contract_id"] == contract["contract_id"]]
    applicable.sort(key=lambda row: row["effective_date"])
    seats = contract["licensed_seats"]
    if applicable:
        seats = int(applicable[0]["seats_before"])
        for row in applicable:
            if row["effective_date"] <= day:
                seats = int(row["seats_after"])
    return seats


def _in_force(contract: dict, day: str) -> bool:
    if contract["status"] == "in_negotiation":
        return False
    if day < contract["start_date"]:
        return False
    if contract["end_date"] and day >= contract["end_date"]:
        return False
    return True


def _daily_arr(contract: dict, seats: int) -> Decimal:
    annual = Decimal(contract["price_per_seat_per_month"]) * seats * 12
    return to_usd(annual, contract["currency"])


def assumption_rows(assumptions: Assumptions | None = None) -> list[tuple[str, str, str, str]]:
    rates = assumptions or load_assumptions()
    notes = {
        "ingest_usd_per_gb": ("USD per GB", "CloudWatch Logs ingestion is $0.50/GB. Anchor for the parsed pipeline."),
        "hot_storage_usd_per_gb_month": ("USD per GB-month", "Indexed hot store. S3 Standard is about $0.023; this is the search-tier planning rate."),
        "cold_storage_usd_per_gb_month": ("USD per GB-month", "Near S3 Standard-IA at about $0.0125/GB-month."),
        "compute_usd_per_million_events": ("USD per million events", "Lambda-style parse plus a cheap detection pass."),
        "support_monthly": ("USD per month", "Planning pool for a small vendor. Split 40% by tenant and 60% by active devices."),
        "soc_tooling_monthly": ("USD per month", "Planning pool, allocated by active devices."),
        "threat_intel_monthly": ("USD per month", "Planning pool, split equally across tenants that uploaded that day."),
    }
    values = {
        "ingest_usd_per_gb": rates.ingest_usd_per_gb,
        "hot_storage_usd_per_gb_month": rates.hot_storage_usd_per_gb_month,
        "cold_storage_usd_per_gb_month": rates.cold_storage_usd_per_gb_month,
        "compute_usd_per_million_events": rates.compute_usd_per_million_events,
        "support_monthly": rates.support_monthly,
        "soc_tooling_monthly": rates.soc_tooling_monthly,
        "threat_intel_monthly": rates.threat_intel_monthly,
    }
    rows = []
    for key, amount in values.items():
        unit, note = notes[key]
        rows.append((key, _text(amount, "0.0001") if amount < 1 else _text(amount), unit, note))
    for plan, (hot, total) in sorted(rates.retention.items()):
        rows.append((f"retention_{plan}", f"{hot}/{total}", "hot days/total days", "Hot days stay on the indexed rate. The rest of the window is cold."))
    return rows


def write_economics(conn, start: date, end: date) -> None:
    """Fill COGS, monthly margin, and the ARR bridge from uploads and contracts already in the database."""
    assumptions = load_assumptions()
    uploads = conn.execute(
        """
        SELECT upload_date, customer_id,
               COUNT(DISTINCT device_id) AS devices,
               SUM(bytes_uploaded) AS bytes,
               SUM(event_count) AS events
        FROM device_daily_uploads
        WHERE upload_date >= ? AND upload_date <= ?
        GROUP BY upload_date, customer_id
        """,
        (start.isoformat(), end.isoformat()),
    ).fetchall()
    customers = {row["customer_id"]: dict(row) for row in conn.execute("SELECT * FROM customers")}
    contracts = [dict(row) for row in conn.execute("SELECT * FROM contracts")]
    changes = [dict(row) for row in conn.execute("SELECT * FROM contract_seat_changes")]
    relationships = [dict(row) for row in conn.execute("SELECT * FROM customer_msp_relationships")]
    from apparition.datalake import lake_totals

    lake = lake_totals(conn)
    by_day: dict[str, dict[str, dict]] = {}
    for row in uploads:
        by_day.setdefault(row["upload_date"], {})[row["customer_id"]] = {
            "devices": int(row["devices"]),
            "bytes": int(row["bytes"]),
            "events": int(row["events"]),
        }
    days = []
    cursor = start
    while cursor <= end:
        days.append(cursor.isoformat())
        cursor += timedelta(days=1)
    ingested: dict[str, list[Decimal]] = {customer_id: [] for customer_id in customers}
    daily_rows = []
    usage_revenue: dict[tuple[str, str], Decimal] = {}
    arr_on: dict[str, dict[str, Decimal]] = {day: {} for day in days}
    for index, day in enumerate(days):
        activity = by_day.get(day, {})
        for customer_id in customers:
            lake_row = lake.get((day, customer_id))
            if lake_row is not None:
                gb = lake_row["gb"]
            else:
                gb = gb_from_bytes(activity.get(customer_id, {}).get("bytes", 0))
            ingested[customer_id].append(gb)
        shares = allocate_fixed(
            [(customer_id, info["devices"]) for customer_id, info in activity.items() if info["devices"] > 0],
            int(day[:4]),
            int(day[5:7]),
            assumptions,
        )
        revenue, arr_snapshot = _revenue_on(day, contracts, changes)
        for customer_id, amount in arr_snapshot.items():
            if amount > 0:
                arr_on[day][customer_id] = amount
        for customer_id, customer in customers.items():
            info = activity.get(customer_id, {"devices": 0, "bytes": 0, "events": 0})
            direct, wholesale, msp_id = revenue.get(customer_id, (Decimal(0), Decimal(0), None))
            if info["devices"] <= 0 and direct == 0 and wholesale == 0:
                continue
            lake_row = lake.get((day, customer_id))
            if lake_row is not None:
                hot, cold = lake_row["hot"], lake_row["cold"]
                events = lake_row["events"]
                query = lake_row["query_cost"]
                usage_revenue[(day, customer_id)] = lake_row["usage_revenue"]
            else:
                hot_days, total_days = assumptions.retention_for(customer["plan"])
                hot, cold = stored_gb(ingested[customer_id], index, hot_days, total_days)
                events = info["events"]
                query = Decimal(0)
            gb = ingested[customer_id][-1]
            ingest, storage, compute = variable_costs(gb, events, hot, cold, int(day[:4]), int(day[5:7]), assumptions)
            compute += query
            allocated = shares.get(customer_id, Decimal(0))
            total = ingest + storage + compute + allocated
            daily_rows.append((
                day,
                customer_id,
                msp_id,
                info["devices"],
                _text(gb, "0.000001"),
                _text(hot + cold, "0.000001"),
                events,
                _text(ingest),
                _text(storage),
                _text(compute),
                _text(allocated),
                _text(total),
            ))
    conn.execute("DELETE FROM cost_assumptions")
    conn.execute("DELETE FROM monthly_arr_bridge")
    conn.execute("DELETE FROM monthly_customer_arr")
    conn.execute("DELETE FROM monthly_unit_economics")
    conn.execute("DELETE FROM daily_cogs")
    conn.executemany(
        "INSERT INTO cost_assumptions (assumption_key, value, unit, note) VALUES (?, ?, ?, ?)",
        assumption_rows(assumptions),
    )
    conn.executemany(
        """
        INSERT INTO daily_cogs (
            usage_date, customer_id, msp_id, devices_active, gb_ingested, gb_stored, events,
            ingest_cost, storage_cost, compute_cost, allocated_cost, total_cogs
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        daily_rows,
    )
    _write_monthly(conn, customers, contracts, changes, days, arr_on, start, end, usage_revenue)


def _revenue_on(day: str, contracts: list[dict], changes: list[dict]):
    """Apparition revenue for the day: direct paper, plus wholesale allocated by resale seats."""
    direct_contracts = []
    partner_contracts = []
    resale_contracts = []
    for contract in contracts:
        if not _in_force(contract, day):
            continue
        if contract["contract_type"] == "direct":
            direct_contracts.append(contract)
        elif contract["contract_type"] == "msp_partner":
            partner_contracts.append(contract)
        elif contract["contract_type"] == "msp_customer":
            resale_contracts.append(contract)
    # customer -> [direct_revenue, wholesale_revenue, msp_id]
    revenue: dict[str, list] = {}
    arr_snapshot: dict[str, Decimal] = {}

    def slot(customer_id: str):
        if customer_id not in revenue:
            revenue[customer_id] = [Decimal(0), Decimal(0), None]
        return revenue[customer_id]

    for contract in direct_contracts:
        seats = _seats_on(contract, changes, day)
        annual = _daily_arr(contract, seats)
        daily = annual / YEAR_DAYS
        bucket = slot(contract["buyer"])
        bucket[0] += daily
        arr_snapshot[contract["buyer"]] = arr_snapshot.get(contract["buyer"], Decimal(0)) + annual
    for contract in partner_contracts:
        seats = _seats_on(contract, changes, day)
        annual = _daily_arr(contract, seats)
        daily = annual / YEAR_DAYS
        weights = []
        for resale in resale_contracts:
            if resale["seller"] != contract["buyer"]:
                continue
            weights.append((resale["buyer"], Decimal(_seats_on(resale, changes, day))))
        weight_total = sum((weight for _buyer, weight in weights), Decimal(0))
        if weight_total == 0:
            continue
        for buyer, weight in weights:
            share = weight / weight_total
            bucket = slot(buyer)
            bucket[1] += daily * share
            bucket[2] = contract["buyer"]
            arr_snapshot[buyer] = arr_snapshot.get(buyer, Decimal(0)) + annual * share
    return {key: (value[0], value[1], value[2]) for key, value in revenue.items()}, arr_snapshot


def _month_ends(first: date, last: date) -> list[tuple[str, str]]:
    rows = []
    cursor = date(first.year, first.month, 1)
    while cursor <= last:
        if cursor.month == 12:
            nxt = date(cursor.year + 1, 1, 1)
        else:
            nxt = date(cursor.year, cursor.month + 1, 1)
        last_day = min(nxt - timedelta(days=1), last)
        if last_day >= first:
            rows.append((last_day.strftime("%Y-%m"), last_day.isoformat()))
        cursor = nxt
    return rows


def _write_monthly(conn, customers: dict, contracts: list[dict], changes: list[dict], days: list[str], arr_on: dict[str, dict[str, Decimal]], start: date, end: date, usage_revenue: dict | None = None) -> None:
    rows = conn.execute("SELECT * FROM daily_cogs").fetchall()
    grouped: dict[tuple, dict] = {}
    for row in rows:
        month = row["usage_date"][:7]
        channel = "msp" if row["msp_id"] else "direct"
        key = (month, row["customer_id"], channel)
        bucket = grouped.setdefault(key, {
            "msp_id": row["msp_id"],
            "days": 0,
            "device_days": 0,
            "gb": Decimal(0),
            "events": 0,
            "ingest": Decimal(0),
            "storage": Decimal(0),
            "compute": Decimal(0),
            "allocated": Decimal(0),
            "cogs": Decimal(0),
            "revenue": Decimal(0),
        })
        if row["msp_id"]:
            bucket["msp_id"] = row["msp_id"]
        bucket["days"] += 1
        bucket["device_days"] += int(row["devices_active"])
        bucket["gb"] += Decimal(row["gb_ingested"])
        bucket["events"] += int(row["events"])
        bucket["ingest"] += Decimal(row["ingest_cost"])
        bucket["storage"] += Decimal(row["storage_cost"])
        bucket["compute"] += Decimal(row["compute_cost"])
        bucket["allocated"] += Decimal(row["allocated_cost"])
        bucket["cogs"] += Decimal(row["total_cogs"])
    daily_channel = {(row["usage_date"], row["customer_id"]): ("msp" if row["msp_id"] else "direct") for row in rows}
    revenue_by_key: dict[tuple, Decimal] = {}

    def ensure(month: str, customer_id: str, channel: str) -> None:
        key = (month, customer_id, channel)
        if key in grouped or customer_id not in customers:
            return
        grouped[key] = {
            "msp_id": None if channel == "direct" else _msp_from_rows(rows, customer_id),
            "days": 0,
            "device_days": 0,
            "gb": Decimal(0),
            "events": 0,
            "ingest": Decimal(0),
            "storage": Decimal(0),
            "compute": Decimal(0),
            "allocated": Decimal(0),
            "cogs": Decimal(0),
            "revenue": Decimal(0),
        }

    for day, snapshot in arr_on.items():
        month = day[:7]
        for customer_id, annual in snapshot.items():
            channel = daily_channel.get((day, customer_id), "direct")
            ensure(month, customer_id, channel)
            revenue_by_key[(month, customer_id, channel)] = revenue_by_key.get((month, customer_id, channel), Decimal(0)) + (annual / YEAR_DAYS)
    for (day, customer_id), extra in (usage_revenue or {}).items():
        if extra == 0:
            continue
        channel = daily_channel.get((day, customer_id), "direct")
        ensure(day[:7], customer_id, channel)
        revenue_by_key[(day[:7], customer_id, channel)] = revenue_by_key.get((day[:7], customer_id, channel), Decimal(0)) + extra
    monthly = []
    for key, bucket in sorted(grouped.items()):
        month, customer_id, channel = key
        customer = customers[customer_id]
        revenue = revenue_by_key.get(key, Decimal(0))
        margin, pct = gross_margin(revenue, bucket["cogs"])
        avg = Decimal(bucket["device_days"]) / Decimal(bucket["days"]) if bucket["days"] else Decimal(0)
        monthly.append((
            month,
            customer_id,
            bucket["msp_id"],
            channel,
            customer["industry"],
            customer["region"],
            customer["plan"],
            bucket["days"],
            bucket["device_days"],
            _text(avg, "0.01"),
            _text(bucket["gb"], "0.000001"),
            bucket["events"],
            _text(bucket["ingest"]),
            _text(bucket["storage"]),
            _text(bucket["compute"]),
            _text(bucket["allocated"]),
            _text(bucket["cogs"]),
            _text(revenue),
            _text(margin),
            None if pct is None else f"{pct:.4f}",
            None if per_device(bucket["cogs"], avg) is None else _text(per_device(bucket["cogs"], avg)),
            None if per_device(revenue, avg) is None else _text(per_device(revenue, avg)),
        ))
    conn.executemany(
        """
        INSERT INTO monthly_unit_economics (
            month, customer_id, msp_id, channel, industry, region, plan, days, device_days,
            avg_active_devices, gb_ingested, events, ingest_cost, storage_cost, compute_cost,
            allocated_cost, total_cogs, recognized_revenue, gross_margin, gross_margin_pct,
            cogs_per_active_device, revenue_per_active_device
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        monthly,
    )
    contract_starts = [
        date.fromisoformat(contract["start_date"])
        for contract in contracts
        if contract["status"] != "in_negotiation"
    ]
    first_day = min(contract_starts) if contract_starts else start
    snapshots: dict[str, dict[str, Decimal]] = {}
    for month, snapshot_day in _month_ends(first_day, end):
        _revenue, annual = _revenue_on(snapshot_day, contracts, changes)
        snapshots[month] = {customer_id: money(amount) for customer_id, amount in annual.items() if amount > 0}
    seen: set[str] = set()
    for month in list(snapshots):
        for customer_id in list(seen):
            snapshots[month].setdefault(customer_id, Decimal(0))
        seen.update(customer_id for customer_id, amount in snapshots[month].items() if amount > 0)
    months = list(snapshots)
    arr_rows = [(month, customer_id, _text(amount)) for month, snapshot in snapshots.items() for customer_id, amount in sorted(snapshot.items())]
    conn.executemany(
        "INSERT INTO monthly_customer_arr (month, customer_id, arr) VALUES (?, ?, ?)",
        arr_rows,
    )
    bridges = []
    first_month_start = date.fromisoformat(months[0] + "-01") if months else start
    _prior_revenue, prior_annual = _revenue_on((first_month_start - timedelta(days=1)).isoformat(), contracts, changes)
    previous = {customer_id: money(amount) for customer_id, amount in prior_annual.items() if amount > 0}
    for month in months:
        current = snapshots[month]
        # Customers absent from the snapshot are zero for the bridge, but do not invent logos
        # that have never appeared. `previous` only contains logos we have seen; zeros included.
        bridge = arr_bridge(previous, {key: value for key, value in current.items() if key in previous or value > 0})
        bridges.append((
            month,
            _text(bridge["starting_arr"]),
            _text(bridge["new_arr"]),
            _text(bridge["expansion_arr"]),
            _text(bridge["contraction_arr"]),
            _text(bridge["churned_arr"]),
            _text(bridge["ending_arr"]),
            bridge["nrr"],
            bridge["grr"],
            bridge["starting_logos"],
            bridge["new_logos"],
            bridge["churned_logos"],
            bridge["ending_logos"],
            bridge["logo_churn"],
        ))
        previous = {customer_id: amount for customer_id, amount in current.items() if amount > 0 or customer_id in previous}
    conn.executemany(
        """
        INSERT INTO monthly_arr_bridge (
            month, starting_arr, new_arr, expansion_arr, contraction_arr, churned_arr, ending_arr,
            nrr, grr, starting_logos, new_logos, churned_logos, ending_logos, logo_churn
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        bridges,
    )


def _msp_from_rows(rows, customer_id: str) -> str | None:
    for row in rows:
        if row["customer_id"] == customer_id and row["msp_id"]:
            return row["msp_id"]
    return None


def _rows(conn, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def load_report(conn, customer_ids: set[str] | None = None) -> dict:
    """Margin, unit cost, and the ARR bridge ready for the API and the growth page."""
    monthly = _rows(conn, "SELECT * FROM monthly_unit_economics ORDER BY month, customer_id")
    arr_rows = _rows(conn, "SELECT * FROM monthly_customer_arr ORDER BY month, customer_id")
    if customer_ids is not None:
        monthly = [row for row in monthly if row["customer_id"] in customer_ids]
        arr_rows = [row for row in arr_rows if row["customer_id"] in customer_ids]
    assumptions = _rows(conn, "SELECT * FROM cost_assumptions ORDER BY assumption_key")
    names = {row["customer_id"]: row["name"] for row in conn.execute("SELECT customer_id, name FROM customers")}
    msp_names = {row["msp_id"]: row["name"] for row in conn.execute("SELECT msp_id, name FROM msps")}
    day_counts = {
        row["month"]: int(row["days"])
        for row in conn.execute(
            "SELECT substr(usage_date, 1, 7) AS month, COUNT(DISTINCT usage_date) AS days FROM daily_cogs GROUP BY 1"
        )
    }
    history: dict[str, dict[str, Decimal]] = {}
    for row in arr_rows:
        history.setdefault(row["month"], {})[row["customer_id"]] = Decimal(row["arr"])
    cohorts = cohort_nrr(history)
    if customer_ids is None:
        bridge = _rows(conn, "SELECT * FROM monthly_arr_bridge ORDER BY month")
    else:
        bridge = []
        ordered = sorted(history)
        previous = {key: value for key, value in history.get(ordered[0], {}).items() if value > 0} if ordered else {}
        for month in ordered[1:]:
            current = history[month]
            item = arr_bridge(previous, {key: value for key, value in current.items() if key in previous or value > 0})
            item["month"] = month
            for field in ("starting_arr", "new_arr", "expansion_arr", "contraction_arr", "churned_arr", "ending_arr"):
                item[field] = _text(item[field])
            bridge.append(item)
            previous = {key: value for key, value in current.items() if value > 0 or key in previous}

    def add_group(bucket: dict, key: str, row: dict) -> None:
        slot = bucket.setdefault(key, {"revenue": Decimal(0), "cogs": Decimal(0), "device_days": 0, "days": 0, "label": key})
        slot["revenue"] += Decimal(row["recognized_revenue"])
        slot["cogs"] += Decimal(row["total_cogs"])
        slot["device_days"] += int(row["device_days"])
        slot["days"] += int(row["days"])

    by_customer: dict[str, dict] = {}
    by_msp: dict[str, dict] = {}
    by_channel: dict[str, dict] = {}
    by_industry: dict[str, dict] = {}
    by_region: dict[str, dict] = {}
    by_plan: dict[str, dict] = {}
    by_month: dict[str, dict] = {}
    for row in monthly:
        add_group(by_customer, row["customer_id"], row)
        by_customer[row["customer_id"]]["name"] = names.get(row["customer_id"], row["customer_id"])
        by_customer[row["customer_id"]]["industry"] = row["industry"]
        by_customer[row["customer_id"]]["region"] = row["region"]
        by_customer[row["customer_id"]]["plan"] = row["plan"]
        by_customer[row["customer_id"]]["channel"] = row["channel"]
        if row["msp_id"]:
            add_group(by_msp, row["msp_id"], row)
            by_msp[row["msp_id"]]["name"] = msp_names.get(row["msp_id"], row["msp_id"])
        add_group(by_channel, row["channel"], row)
        add_group(by_industry, row["industry"], row)
        add_group(by_region, row["region"], row)
        add_group(by_plan, row["plan"], row)
        add_group(by_month, row["month"], row)

    def finish(slot: dict, days: int | None = None) -> dict:
        margin, pct = gross_margin(slot["revenue"], slot["cogs"])
        divisor = days if days is not None else slot.get("days")
        avg = Decimal(slot["device_days"]) / Decimal(divisor) if divisor else Decimal(0)
        flag = ""
        if pct is not None and pct < 0:
            flag = "unprofitable"
        elif pct is not None and pct >= Decimal("0.90"):
            flag = "shelfware"
        return {
            "label": slot.get("name") or slot.get("label"),
            "name": slot.get("name"),
            "industry": slot.get("industry"),
            "region": slot.get("region"),
            "plan": slot.get("plan"),
            "channel": slot.get("channel"),
            "recognized_revenue": _text(slot["revenue"]),
            "total_cogs": _text(slot["cogs"]),
            "gross_margin": _text(margin),
            "gross_margin_pct": None if pct is None else f"{pct:.4f}",
            "cogs_per_active_device": None if per_device(slot["cogs"], avg) is None else _text(per_device(slot["cogs"], avg)),
            "revenue_per_active_device": None if per_device(slot["revenue"], avg) is None else _text(per_device(slot["revenue"], avg)),
            "flag": flag,
        }

    total_days = sum(day_counts.values()) or None
    customers_out = []
    for key, slot in by_customer.items():
        item = finish(slot)
        item["customer_id"] = key
        customers_out.append(item)
    customers_out.sort(key=lambda item: Decimal(item["gross_margin_pct"] or "0"))
    msps_out = []
    for key, slot in by_msp.items():
        item = finish(slot, total_days)
        item["msp_id"] = key
        item["name"] = slot.get("name", key)
        if item["gross_margin_pct"] is not None and Decimal(item["gross_margin_pct"]) < Decimal("0.40") and Decimal(item["recognized_revenue"]) >= Decimal("20000"):
            item["flag"] = "dilutive"
        elif item["flag"] == "shelfware":
            item["flag"] = ""
        msps_out.append(item)
    msps_out.sort(key=lambda item: Decimal(item["gross_margin_pct"] or "0"))

    def grouped(source: dict) -> list[dict]:
        items = []
        for key, slot in sorted(source.items()):
            item = finish(slot, total_days)
            item["key"] = key
            items.append(item)
        return items

    months_out = []
    for month, slot in sorted(by_month.items()):
        item = finish(slot, day_counts.get(month))
        item["month"] = month
        months_out.append(item)
    company = finish(
        {"revenue": sum((Decimal(item["recognized_revenue"]) for item in months_out), Decimal(0)),
         "cogs": sum((Decimal(item["total_cogs"]) for item in months_out), Decimal(0)),
         "device_days": sum(slot["device_days"] for slot in by_month.values()),
         "label": "Apparition"},
        total_days,
    )
    latest = bridge[-1] if bridge else None
    return {
        "definition": "Recognized revenue is Apparition ARR divided by 365. COGS is ingest, hot and cold storage, compute, and allocated support, tooling, and threat intel.",
        "company": company,
        "months": months_out,
        "customers": customers_out,
        "msps": msps_out,
        "channels": grouped(by_channel),
        "industries": grouped(by_industry),
        "regions": grouped(by_region),
        "plans": grouped(by_plan),
        "bridge": bridge,
        "latest_bridge": latest,
        "cohorts": cohorts,
        "assumptions": assumptions,
    }


def forecast_book() -> dict[str, dict]:
    """Steady-state month for the named fleet. Used to check the outliers without a full backfill."""
    from apparition.usage import CUSTOMER_CATALOG, OS_SLOTS, checkin_probability, form_factor_for

    assumptions = load_assumptions()
    wednesday = date(2026, 11, 18)
    saturday = date(2026, 11, 21)
    results = {}
    active_counts = {}
    daily_gb = {}
    daily_events = {}
    for customer in CUSTOMER_CATALOG:
        if customer.churn_days_ago is not None:
            continue
        slots = OS_SLOTS[customer.industry]
        devices = max(12, int(round(customer.employee_count * customer.device_ratio)))
        gb = Decimal(0)
        events = 0
        active = Decimal(0)
        for index in range(devices):
            os_name = slots[index % len(slots)]
            factor = form_factor_for(os_name, index)
            checkin = (
                Decimal(str(checkin_probability(customer.personality, factor, wednesday))) * 5
                + Decimal(str(checkin_probability(customer.personality, factor, saturday))) * 2
            ) / 7
            nbytes, event_count = telemetry_volume(os_name, factor, customer.industry, 500, assumptions)
            active += checkin
            gb += checkin * gb_from_bytes(nbytes)
            events += int(checkin * event_count)
        active_counts[customer.customer_id] = active
        daily_gb[customer.customer_id] = gb
        daily_events[customer.customer_id] = events
        results[customer.customer_id] = {"plan": customer.plan, "industry": customer.industry}
    shares = allocate_fixed([(key, int(value)) for key, value in active_counts.items() if value >= 1], 2026, 11, assumptions)
    for customer_id, info in results.items():
        hot_days, total_days = assumptions.retention_for(info["plan"])
        gb = daily_gb[customer_id]
        hot = gb * hot_days
        cold = gb * max(0, total_days - hot_days)
        ingest, storage, compute = variable_costs(gb, daily_events[customer_id], hot, cold, 2026, 11, assumptions)
        allocated = shares.get(customer_id, Decimal(0))
        info["daily_cogs"] = ingest + storage + compute + allocated
        info["active"] = active_counts[customer_id]
    return results
