"""Simulated customer usage. A device is active on a day only if it uploaded that day.

Nothing in this module contacts a network or a real sensor.
"""

import csv
import sqlite3
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from apparition.contracts import SCHEMA as CONTRACT_SCHEMA
from apparition.contracts import snapshot as commercial_snapshot
from apparition.contracts import write_commercials
from apparition.datalake import SCHEMA as DATALAKE_SCHEMA
from apparition.datalake import lake_report, record_query, write_datalake
from apparition.economics import SCHEMA as ECONOMICS_SCHEMA
from apparition.economics import load_report, telemetry_volume, write_economics


@dataclass(frozen=True)
class CustomerProfile:
    customer_id: str
    name: str
    industry: str
    plan: str
    region: str
    country: str
    city: str
    employee_count: int
    device_ratio: float
    personality: str
    signup_days_ago: int
    churn_days_ago: int | None
    description: str


# Fictional organizations. Cities are real places; the companies are not.
CUSTOMER_CATALOG = (
    CustomerProfile(
        "pemberwick", "Pemberwick Savings Bank", "Banking", "business", "us-northeast",
        "United States", "Portsmouth", 1500, 1.35, "branch_hours", 420, None,
        "New England community bank that locks the branches at four and leaves the core servers running.",
    ),
    CustomerProfile(
        "northwharf", "Northwharf Credit Union", "Credit union", "starter", "us-northwest",
        "United States", "Bellingham", 260, 1.15, "branch_hours", 90, None,
        "Member-owned credit union on the Washington coast; laptops go home Friday and stay dark until Monday.",
    ),
    CustomerProfile(
        "lakeshore", "Lakeshore Regional Health", "Hospital", "enterprise", "us-midwest",
        "United States", "Toledo", 5800, 0.58, "always_on", 500, None,
        "Four-hospital system around the western Lake Erie shore; nursing stations check in through the night.",
    ),
    CustomerProfile(
        "kestrel-holm", "Kestrel & Holm LLP", "Legal", "business", "us-midwest",
        "United States", "Chicago", 680, 1.25, "office_hours", 260, None,
        "A litigation firm whose MacBooks go silent from Friday evening until Monday morning.",
    ),
    CustomerProfile(
        "redkettle", "Red Kettle Outfitters", "Retail", "enterprise", "us-south",
        "United States", "Austin", 4600, 0.40, "retail_calendar", 330, None,
        "Texas outdoor chain whose registers and back-office PCs get louder from mid-November through Christmas.",
    ),
    CustomerProfile(
        "blackbriar", "Blackbriar University", "University", "business", "us-northeast",
        "United States", "Burlington", 2600, 0.62, "academic_us", 400, None,
        "A Vermont university; faculty laptops vanish over summer and the winter break, while labs stay mixed.",
    ),
    CustomerProfile(
        "calder-county", "Calder County", "Government", "business", "us-mountain",
        "United States", "Grand Junction", 1800, 0.72, "civic_hours", 200, None,
        "A western Colorado county government that shuts the counters on weekends and federal holidays.",
    ),
    CustomerProfile(
        "hartmoor", "Hartmoor Energy", "Energy", "enterprise", "us-south",
        "United States", "Oklahoma City", 3400, 0.80, "always_on", 450, None,
        "A plains utility with control-room servers that do not notice nights, weekends, or holidays.",
    ),
    CustomerProfile(
        "niederbach", "Niederbach Maschinen GmbH", "Manufacturing", "enterprise", "eu-central",
        "Germany", "Stuttgart", 3000, 0.66, "plant_de", 380, None,
        "A Baden-Württemberg machine builder; the plant rests on weekends and German public holidays, the servers do not.",
    ),
    CustomerProfile(
        "cinderwell", "Cinderwell Polytechnic", "University", "business", "uk",
        "United Kingdom", "Manchester", 1400, 0.58, "academic_uk", 210, None,
        "A Manchester polytechnic whose labs empty out for the long summer holiday.",
    ),
    CustomerProfile(
        "pampas-mercado", "Pampas Mercado", "Retail", "business", "latam",
        "Argentina", "Córdoba", 4200, 0.35, "retail_calendar", 290, None,
        "An interior-Argentina grocer with shared tills that get busier heading into the year-end holidays.",
    ),
    CustomerProfile(
        "kinabalu", "Kinabalu Digital", "Technology", "starter", "apac",
        "Singapore", "Singapore", 140, 1.25, "startup", 55, None,
        "A young Singapore product studio, almost all MacBook laptops and a couple of Linux build servers.",
    ),
    CustomerProfile(
        "harbourline", "Harbourline Managed Defense", "MSSP", "mssp", "canada",
        "Canada", "Halifax", 360, 4.8, "soc_24x7", 360, None,
        "An Atlantic Canada MSSP; the sensors sit on the managed estate, and the SOC follows the sun.",
    ),
    CustomerProfile(
        "glassfinch", "Glassfinch", "Technology", "starter", "us-west",
        "United States", "Boulder", 80, 1.30, "startup", 25, None,
        "A Boulder startup still onboarding; founders' laptops check in on Saturdays and servers are scarce.",
    ),
    CustomerProfile(
        "hearth-twine", "Hearth & Twine", "Retail", "starter", "us-mountain",
        "United States", "Boise", 70, 0.45, "retail_calendar", 150, 40,
        "A small Boise home-goods shop that closed its registers and stopped sending sensor data.",
    ),
    CustomerProfile(
        "pinon-health", "Pinon Home Health", "Healthcare", "business", "us-mountain",
        "United States", "Santa Fe", 240, 0.50, "office_hours", 240, 75,
        "A Santa Fe home-health nonprofit that left the service after a quiet summer.",
    ),
)

OS_SLOTS = {
    "Banking": ["Windows 11"] * 12 + ["Windows Server 2022"] * 5 + ["macOS 14"] * 2 + ["Ubuntu 24.04"] * 1,
    "Credit union": ["Windows 11"] * 14 + ["Windows Server 2022"] * 3 + ["macOS 14"] * 2 + ["Ubuntu 24.04"] * 1,
    "Hospital": ["Windows 11"] * 14 + ["Windows Server 2022"] * 5 + ["Ubuntu 24.04"] * 1,
    "Healthcare": ["Windows 11"] * 14 + ["Windows Server 2022"] * 4 + ["macOS 14"] * 1 + ["Ubuntu 24.04"] * 1,
    "Legal": ["macOS 14"] * 8 + ["Windows 11"] * 8 + ["Windows Server 2022"] * 2 + ["Ubuntu 24.04"] * 2,
    "Retail": ["Windows 11"] * 15 + ["Windows Server 2022"] * 3 + ["Ubuntu 24.04"] * 2,
    "University": ["macOS 14"] * 6 + ["macOS 15"] * 3 + ["Windows 11"] * 6 + ["Ubuntu 24.04"] * 3 + ["Windows Server 2022"] * 2,
    "Government": ["Windows 11"] * 13 + ["Windows Server 2022"] * 5 + ["Ubuntu 24.04"] * 2,
    "Energy": ["Windows 11"] * 8 + ["Windows Server 2022"] * 6 + ["Ubuntu 24.04"] * 5 + ["macOS 14"] * 1,
    "Manufacturing": ["Windows 11"] * 8 + ["Windows Server 2022"] * 6 + ["Ubuntu 24.04"] * 5 + ["macOS 14"] * 1,
    "Technology": ["macOS 14"] * 8 + ["macOS 15"] * 7 + ["Ubuntu 24.04"] * 4 + ["Windows Server 2022"] * 1,
    "MSSP": ["Windows 11"] * 6 + ["Ubuntu 24.04"] * 6 + ["Windows Server 2022"] * 6 + ["macOS 14"] * 2,
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    industry TEXT NOT NULL,
    plan TEXT NOT NULL,
    region TEXT NOT NULL,
    country TEXT,
    city TEXT,
    employee_count INTEGER,
    description TEXT,
    device_count INTEGER NOT NULL,
    signup_date TEXT NOT NULL,
    status TEXT NOT NULL,
    churned_date TEXT
);
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    hostname TEXT NOT NULL,
    os TEXT NOT NULL,
    form_factor TEXT NOT NULL,
    sensor_version TEXT NOT NULL,
    status TEXT NOT NULL,
    enrolled_at TEXT NOT NULL,
    decommissioned_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);
CREATE TABLE IF NOT EXISTS device_daily_uploads (
    upload_date TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    bytes_uploaded INTEGER NOT NULL,
    event_count INTEGER NOT NULL,
    sensor_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_uploads_day_customer ON device_daily_uploads(upload_date, customer_id);
CREATE INDEX IF NOT EXISTS idx_uploads_device_day ON device_daily_uploads(device_id, upload_date);
CREATE TABLE IF NOT EXISTS msps (
    msp_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    msp_type TEXT NOT NULL,
    region TEXT NOT NULL,
    country TEXT,
    city TEXT,
    employee_count INTEGER,
    services TEXT NOT NULL,
    partner_tier TEXT NOT NULL,
    signup_date TEXT NOT NULL,
    description TEXT
);
CREATE TABLE IF NOT EXISTS customer_msp_relationships (
    relationship_id INTEGER PRIMARY KEY,
    customer_id TEXT NOT NULL,
    msp_id TEXT NOT NULL,
    relationship_type TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT,
    billing TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
    FOREIGN KEY (msp_id) REFERENCES msps(msp_id)
);
CREATE INDEX IF NOT EXISTS idx_rel_customer ON customer_msp_relationships(customer_id, start_date);
CREATE INDEX IF NOT EXISTS idx_rel_msp ON customer_msp_relationships(msp_id, start_date);
""" + CONTRACT_SCHEMA + ECONOMICS_SCHEMA + DATALAKE_SCHEMA

MANAGED_TYPES = ("fully_managed", "co_managed", "after_hours")

DEFINITION = "A device is active on a day if it uploaded sensor data to the cloud that day."
@dataclass(frozen=True)
class MspProfile:
    msp_id: str
    name: str
    msp_type: str
    region: str
    country: str
    city: str
    employee_count: int
    services: str
    partner_tier: str
    signup_days_ago: int
    description: str


MSP_CATALOG = (
    MspProfile(
        "hearthstone", "Hearthstone Regional IT", "MSP", "us-northeast", "United States", "Portland",
        85, "Managed detection and response", "select", 700,
        "A New England MSP that still answers the phone. Clinics, law offices, community banks, and town IT.",
    ),
    MspProfile(
        "northwatch", "Northwatch MDR", "MDR", "us-mountain", "United States", "Denver",
        640, "24/7 monitoring, managed detection and response", "premier", 900,
        "National MDR desk. Daytime SOCs keep their own analysts; Northwatch covers the night.",
    ),
    MspProfile(
        "greywater", "Greywater Signal", "MSSP", "uk", "United Kingdom", "Manchester",
        220, "24/7 monitoring, managed detection and response", "premier", 500,
        "UK MSSP on GMT. The polytechnic is fully managed; the German plant keeps its own day shift.",
    ),
    MspProfile(
        "lantern", "Lantern Pacific", "MSP", "apac", "Singapore", "Singapore",
        70, "Managed detection and response, 24/7 monitoring", "select", 400,
        "Singapore MSP for small product studios that do not want to staff a night shift.",
    ),
    MspProfile(
        "copperline", "Copperline Partners", "reseller", "us-south", "United States", "Dallas",
        140, "Licensing and resale only", "registered", 600,
        "A channel reseller. They sell the subscription and do not sit in the console.",
    ),
    MspProfile(
        "harbourline", "Harbourline Managed Defense", "MSSP", "canada", "Canada", "Halifax",
        360, "24/7 monitoring, managed detection and response", "premier", 360,
        "Atlantic Canada MSSP. They once ran Calder County, then the county took the console back.",
    ),
)

PERSONALITIES = {item.customer_id: item.personality for item in CUSTOMER_CATALOG}
INDUSTRIES = {item.customer_id: item.industry for item in CUSTOMER_CATALOG}


def personality_for(customer_id: str) -> str:
    return PERSONALITIES.get(customer_id, "office_hours")


def industry_for(customer_id: str) -> str:
    return INDUSTRIES.get(customer_id, "Technology")


def _managed_exists() -> str:
    return """
    EXISTS (
        SELECT 1 FROM customer_msp_relationships r
        WHERE r.customer_id = device_daily_uploads.customer_id
          AND r.relationship_type != 'resale_only'
          AND r.start_date <= device_daily_uploads.upload_date
          AND (r.end_date IS NULL OR r.end_date > device_daily_uploads.upload_date)
          MSP_FILTER
    )
    """


def _on(end: date, profile: CustomerProfile, days_after_signup: int = 0) -> str:
    return (end - timedelta(days=profile.signup_days_ago) + timedelta(days=days_after_signup)).isoformat()


def _churn(end: date, profile: CustomerProfile) -> str | None:
    if profile.churn_days_ago is None:
        return None
    return (end - timedelta(days=profile.churn_days_ago)).isoformat()


def build_relationships(selected: tuple[CustomerProfile, ...], end: date) -> list[tuple]:
    """Partner history. Resale-only does not count as operating the tenant."""
    by_id = {item.customer_id: item for item in selected}

    def add(rows, customer_id, msp_id, relationship_type, billing, start, end_date):
        if customer_id not in by_id:
            return
        rows.append((customer_id, msp_id, relationship_type, start, end_date, billing))

    rows: list[tuple] = []
    pemberwick = by_id.get("pemberwick")
    northwharf = by_id.get("northwharf")
    kestrel = by_id.get("kestrel-holm")
    pinon = by_id.get("pinon-health")
    calder = by_id.get("calder-county")
    lakeshore = by_id.get("lakeshore")
    redkettle = by_id.get("redkettle")
    hartmoor = by_id.get("hartmoor")
    cinderwell = by_id.get("cinderwell")
    niederbach = by_id.get("niederbach")
    kinabalu = by_id.get("kinabalu")
    hearth = by_id.get("hearth-twine")
    if pemberwick:
        add(rows, "pemberwick", "hearthstone", "fully_managed", "through_msp", _on(end, pemberwick), None)
    if northwharf:
        add(rows, "northwharf", "hearthstone", "fully_managed", "through_msp", _on(end, northwharf), None)
    if kestrel:
        switched = _on(end, kestrel, 120)
        add(rows, "kestrel-holm", "copperline", "resale_only", "through_msp", _on(end, kestrel), switched)
        add(rows, "kestrel-holm", "hearthstone", "fully_managed", "through_msp", switched, None)
    if pinon:
        add(rows, "pinon-health", "hearthstone", "fully_managed", "through_msp", _on(end, pinon), _churn(end, pinon))
    if calder:
        to_hearth = _on(end, calder, 60)
        in_house = (end - timedelta(days=60)).isoformat()
        add(rows, "calder-county", "harbourline", "fully_managed", "through_msp", _on(end, calder), to_hearth)
        add(rows, "calder-county", "hearthstone", "fully_managed", "through_msp", to_hearth, in_house)
    if lakeshore:
        add(rows, "lakeshore", "northwatch", "after_hours", "direct", _on(end, lakeshore), None)
    if redkettle:
        add(rows, "redkettle", "northwatch", "co_managed", "direct", _on(end, redkettle), None)
    if hartmoor:
        add(rows, "hartmoor", "northwatch", "after_hours", "direct", _on(end, hartmoor), (end - timedelta(days=100)).isoformat())
    if cinderwell:
        add(rows, "cinderwell", "greywater", "fully_managed", "through_msp", _on(end, cinderwell), None)
    if niederbach:
        add(rows, "niederbach", "greywater", "after_hours", "direct", _on(end, niederbach), None)
    if kinabalu:
        add(rows, "kinabalu", "lantern", "fully_managed", "through_msp", _on(end, kinabalu), None)
    if hearth:
        add(rows, "hearth-twine", "copperline", "resale_only", "through_msp", _on(end, hearth), _churn(end, hearth))
    return rows


def utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _crc(text: str) -> int:
    return zlib.crc32(text.encode()) & 0xFFFFFFFF


def sensor_version(day: date, index: int, end: date) -> str:
    age = (end - day).days
    lagging = index % 5 == 0
    if age > 120:
        return "1.4.2"
    if age > 45:
        return "1.4.2" if lagging else "1.5.4"
    return "1.5.4" if lagging else "1.6.2"


def _ensure_customer_columns(conn: sqlite3.Connection) -> None:
    present = {row[1] for row in conn.execute("PRAGMA table_info(customers)")}
    for name, declaration in (
        ("country", "TEXT"),
        ("city", "TEXT"),
        ("employee_count", "INTEGER"),
        ("description", "TEXT"),
    ):
        if name not in present:
            conn.execute(f"ALTER TABLE customers ADD COLUMN {name} {declaration}")


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (weekday - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _us_holiday(day: date) -> bool:
    if (day.month, day.day) in {(1, 1), (7, 4), (12, 25)}:
        return True
    if day == _nth_weekday(day.year, 9, 0, 1):
        return True
    if day == _nth_weekday(day.year, 11, 3, 4):
        return True
    return False


def _school_break(personality: str, day: date) -> bool:
    if personality == "academic_us":
        if (day.month == 6 and day.day >= 8) or day.month == 7 or (day.month == 8 and day.day <= 24):
            return True
        if (day.month == 12 and day.day >= 20) or (day.month == 1 and day.day <= 5):
            return True
        thanksgiving = _nth_weekday(day.year, 11, 3, 4)
        if thanksgiving <= day <= thanksgiving + timedelta(days=3):
            return True
    if personality == "academic_uk":
        if (day.month == 7 and day.day >= 18) or day.month == 8 or (day.month == 9 and day.day <= 7):
            return True
        if (day.month == 12 and day.day >= 18) or (day.month == 1 and day.day <= 4):
            return True
    return False


def _retail_peak(day: date) -> bool:
    return (day.month == 11 and day.day >= 15) or (day.month == 12 and day.day <= 24)


def checkin_probability(personality: str, form_factor: str, day: date) -> float:
    """Share of endpoints expected to upload on this calendar day. Servers stay up."""
    weekend = day.weekday() >= 5
    if form_factor == "server":
        return 0.97 if _school_break(personality, day) or _us_holiday(day) else 0.99
    if personality == "always_on":
        probability = 0.78 if weekend else 0.91
    elif personality == "soc_24x7":
        probability = 0.70 if weekend else 0.90
    elif personality == "startup":
        probability = 0.55 if weekend else 0.90
    elif personality == "retail_calendar":
        probability = 0.48 if weekend else 0.88
        if _retail_peak(day):
            probability = min(0.97, probability + 0.08)
    elif personality in {"academic_us", "academic_uk"}:
        probability = 0.22 if weekend else 0.84
        if _school_break(personality, day):
            probability = 0.12 if weekend else 0.34
    elif personality == "branch_hours":
        probability = 0.16 if weekend else 0.90
    elif personality == "office_hours":
        probability = 0.12 if weekend else 0.92
    elif personality == "civic_hours":
        probability = 0.08 if weekend else 0.90
        if _us_holiday(day):
            probability = 0.12
    elif personality == "plant_de":
        probability = 0.18 if weekend else 0.93
        if (day.month, day.day) in {(1, 1), (5, 1), (10, 3), (12, 25), (12, 26)}:
            probability = 0.22
    else:
        probability = 0.40 if weekend else 0.87
    return probability


def form_factor_for(os_name: str, index: int) -> str:
    if "Server" in os_name:
        return "server"
    if os_name.startswith("Ubuntu") and index % 4 == 0:
        return "server"
    return "laptop"


class UsageStore:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.db_path = data_dir / "usage.db"
        self.upload_dir = data_dir / "device_uploads"
        self.export_dir = data_dir / "exports"

    @contextmanager
    def connect(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _ensure_customer_columns(conn)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def summary(self) -> dict:
        with self.connect() as conn:
            customers = conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
            devices = conn.execute("SELECT COUNT(*) AS n FROM devices").fetchone()["n"]
            bounds = conn.execute(
                "SELECT MIN(upload_date) AS start, MAX(upload_date) AS end FROM device_daily_uploads"
            ).fetchone()
            latest = bounds["end"]
            latest_dad = 0
            if latest:
                latest_dad = conn.execute(
                    "SELECT COUNT(DISTINCT device_id) AS n FROM device_daily_uploads WHERE upload_date = ?",
                    (latest,),
                ).fetchone()["n"]
        return {
            "customers": customers,
            "devices": devices,
            "start": bounds["start"] if bounds else None,
            "end": latest,
            "latest_active_devices": latest_dad,
            "definition": DEFINITION,
        }

    def list_customers(self) -> list[dict]:
        with self.connect() as conn:
            latest = conn.execute("SELECT MAX(upload_date) AS d FROM device_daily_uploads").fetchone()["d"]
            counts = {}
            if latest:
                for row in conn.execute(
                    """
                    SELECT customer_id, COUNT(DISTINCT device_id) AS n
                    FROM device_daily_uploads WHERE upload_date = ?
                    GROUP BY customer_id
                    """,
                    (latest,),
                ):
                    counts[row["customer_id"]] = row["n"]
            rows = conn.execute("SELECT * FROM customers ORDER BY name").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["latest_active_devices"] = counts.get(row["customer_id"], 0)
            item["latest_date"] = latest
            result.append(item)
        return result

    def get_customer(self, customer_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
        return dict(row) if row else None

    def list_devices(self, customer_id: str, limit: int, offset: int) -> tuple[list[dict], int]:
        with self.connect() as conn:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM devices WHERE customer_id = ?",
                (customer_id,),
            ).fetchone()["n"]
            rows = conn.execute(
                """
                SELECT * FROM devices WHERE customer_id = ?
                ORDER BY device_id LIMIT ? OFFSET ?
                """,
                (customer_id, limit, offset),
            ).fetchall()
        return [dict(row) for row in rows], total

    def active_devices(
        self,
        grain: str,
        start: str,
        end: str,
        customer_id: str | None = None,
        msp_id: str | None = None,
        coverage: str | None = None,
    ) -> list[dict]:
        if grain == "day":
            period = "upload_date"
        elif grain == "week":
            period = "strftime('%Y-%W', upload_date)"
        elif grain == "month":
            period = "strftime('%Y-%m', upload_date)"
        else:
            raise ValueError(grain)
        clauses = ["upload_date >= ?", "upload_date <= ?"]
        params: list = [start, end]
        if customer_id:
            clauses.append("customer_id = ?")
            params.append(customer_id)
        managed = _managed_exists()
        if msp_id:
            clauses.append(managed.replace("MSP_FILTER", "AND r.msp_id = ?"))
            params.append(msp_id)
        elif coverage == "msp":
            clauses.append(managed.replace("MSP_FILTER", ""))
        elif coverage == "direct":
            clauses.append("NOT " + managed.replace("MSP_FILTER", ""))
        where = " AND ".join(clauses)
        sql = f"""
            SELECT {period} AS period, COUNT(DISTINCT device_id) AS active_devices
            FROM device_daily_uploads
            WHERE {where}
            GROUP BY period
            ORDER BY period
        """
        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [{"period": row["period"], "active_devices": row["active_devices"]} for row in rows]

    def list_msps(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM msps ORDER BY name").fetchall()
        return [dict(row) for row in rows]

    def get_msp(self, msp_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM msps WHERE msp_id = ?", (msp_id,)).fetchone()
        return dict(row) if row else None

    def relationships_for(self, *, msp_id: str | None = None, customer_id: str | None = None) -> list[dict]:
        clauses = []
        params: list = []
        if msp_id:
            clauses.append("r.msp_id = ?")
            params.append(msp_id)
        if customer_id:
            clauses.append("r.customer_id = ?")
            params.append(customer_id)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT r.relationship_id, r.customer_id, c.name AS customer_name, r.msp_id, m.name AS msp_name,
                       r.relationship_type, r.start_date, r.end_date, r.billing
                FROM customer_msp_relationships r
                JOIN customers c ON c.customer_id = r.customer_id
                JOIN msps m ON m.msp_id = r.msp_id
                {where}
                ORDER BY r.start_date, r.customer_id
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def coverage_on(self, on_date: str) -> dict[str, dict]:
        """Operating partner for each customer on a date. Resale-only stays direct."""
        covering = {}
        for row in self.relationships_for():
            if row["relationship_type"] == "resale_only":
                continue
            if row["start_date"] <= on_date and (row["end_date"] is None or row["end_date"] > on_date):
                covering[row["customer_id"]] = row
        return covering

    def active_customer_ids(self, msp_id: str, on_date: str) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT DISTINCT customer_id FROM customer_msp_relationships r
                WHERE msp_id = ?
                  AND relationship_type != 'resale_only'
                  AND start_date <= ?
                  AND (end_date IS NULL OR end_date > ?)
                ORDER BY customer_id
                """,
                (msp_id, on_date, on_date),
            ).fetchall()
        return [row["customer_id"] for row in rows]

    def lake(self, customer_id: str | None = None) -> dict:
        with self.connect() as conn:
            return lake_report(conn, customer_id)

    def add_lake_query(self, customer_id: str, actor: str, query_type: str, query_text: str, origin: str) -> dict | None:
        with self.connect() as conn:
            if conn.execute("SELECT 1 FROM customers WHERE customer_id = ?", (customer_id,)).fetchone() is None:
                return None
            return record_query(conn, customer_id, actor, query_type, query_text, origin)

    def economics(self, customer_ids: set[str] | None = None) -> dict:
        with self.connect() as conn:
            return load_report(conn, customer_ids)

    def commercials(self, as_of: str | None = None) -> dict:
        as_of = as_of or (self.summary().get("end") or utc_today().isoformat())
        with self.connect() as conn:
            return commercial_snapshot(conn, as_of)

    def export_csv(self) -> dict[str, int]:
        self.export_dir.mkdir(parents=True, exist_ok=True)
        counts = {}
        with self.connect() as conn:
            counts["customers"] = _write_query(
                conn,
                self.export_dir / "customers.csv",
                """
                SELECT customer_id, name, industry, region, country, city, employee_count, plan,
                       signup_date, status, churned_date, description, device_count
                FROM customers ORDER BY customer_id
                """,
            )
            counts["devices"] = _write_query(
                conn,
                self.export_dir / "devices.csv",
                """
                SELECT device_id, customer_id, hostname, os, form_factor, sensor_version, status,
                       enrolled_at, decommissioned_at, first_seen, last_seen
                FROM devices ORDER BY device_id
                """,
            )
            counts["msps"] = _write_query(
                conn,
                self.export_dir / "msps.csv",
                """
                SELECT msp_id, name, msp_type, region, country, city, employee_count, services,
                       partner_tier, signup_date, description
                FROM msps ORDER BY msp_id
                """,
            )
            counts["customer_msp_relationships"] = _write_query(
                conn,
                self.export_dir / "customer_msp_relationships.csv",
                """
                SELECT relationship_id, customer_id, msp_id, relationship_type, start_date, end_date, billing
                FROM customer_msp_relationships ORDER BY relationship_id
                """,
            )
            counts["contracts"] = _write_query(
                conn,
                self.export_dir / "contracts.csv",
                """
                SELECT contract_id, contract_type, seller, buyer, start_date, end_date, term_months,
                       auto_renew, status, licensed_seats, price_per_seat_per_month, list_price, discount_pct,
                       billing_frequency, payment_terms, currency, total_contract_value, annual_recurring_revenue,
                       overage_policy, plan, description
                FROM contracts ORDER BY contract_id
                """,
            )
            counts["contract_seat_changes"] = _write_query(
                conn,
                self.export_dir / "contract_seat_changes.csv",
                """
                SELECT change_id, contract_id, effective_date, seats_before, seats_after, reason
                FROM contract_seat_changes ORDER BY effective_date, change_id
                """,
            )
            counts["invoices"] = _write_query(
                conn,
                self.export_dir / "invoices.csv",
                """
                SELECT invoice_id, contract_id, invoice_date, due_date, amount, currency, paid_date, status
                FROM invoices ORDER BY invoice_date, invoice_id
                """,
            )
            counts["cost_assumptions"] = _write_query(
                conn,
                self.export_dir / "cost_assumptions.csv",
                "SELECT assumption_key, value, unit, note FROM cost_assumptions ORDER BY assumption_key",
            )
            counts["daily_cogs"] = _write_query(
                conn,
                self.export_dir / "daily_cogs.csv",
                """
                SELECT usage_date, customer_id, msp_id, devices_active, gb_ingested, gb_stored, events,
                       ingest_cost, storage_cost, compute_cost, allocated_cost, total_cogs
                FROM daily_cogs ORDER BY usage_date, customer_id
                """,
            )
            counts["monthly_unit_economics"] = _write_query(
                conn,
                self.export_dir / "monthly_unit_economics.csv",
                """
                SELECT month, customer_id, msp_id, channel, industry, region, plan, days, device_days,
                       avg_active_devices, gb_ingested, events, ingest_cost, storage_cost, compute_cost,
                       allocated_cost, total_cogs, recognized_revenue, gross_margin, gross_margin_pct,
                       cogs_per_active_device, revenue_per_active_device
                FROM monthly_unit_economics ORDER BY month, customer_id, channel
                """,
            )
            counts["monthly_customer_arr"] = _write_query(
                conn,
                self.export_dir / "monthly_customer_arr.csv",
                "SELECT month, customer_id, arr FROM monthly_customer_arr ORDER BY month, customer_id",
            )
            counts["monthly_arr_bridge"] = _write_query(
                conn,
                self.export_dir / "monthly_arr_bridge.csv",
                """
                SELECT month, starting_arr, new_arr, expansion_arr, contraction_arr, churned_arr, ending_arr,
                       nrr, grr, starting_logos, new_logos, churned_logos, ending_logos, logo_churn
                FROM monthly_arr_bridge ORDER BY month
                """,
            )
            counts["datalake_sources"] = _write_query(
                conn,
                self.export_dir / "datalake_sources.csv",
                """
                SELECT source_id, customer_id, source_type, name, description
                FROM datalake_sources ORDER BY customer_id, source_type
                """,
            )
            counts["datalake_entitlements"] = _write_query(
                conn,
                self.export_dir / "datalake_entitlements.csv",
                """
                SELECT customer_id, contract_id, plan, base_retention_days, addon_retention_days,
                       retention_days, hot_days, addon_usd_per_seat_month, allowance_gb_per_seat_day,
                       overage_usd_per_gb
                FROM datalake_entitlements ORDER BY customer_id
                """,
            )
            counts["datalake_daily_ingest"] = _write_query(
                conn,
                self.export_dir / "datalake_daily_ingest.csv",
                """
                SELECT usage_date, customer_id, source_type, gb_ingested, events
                FROM datalake_daily_ingest ORDER BY usage_date, customer_id, source_type
                """,
            )
            counts["datalake_storage_daily"] = _write_query(
                conn,
                self.export_dir / "datalake_storage_daily.csv",
                """
                SELECT usage_date, customer_id, retention_days, hot_days, gb_ingested, gb_hot, gb_cold,
                       gb_stored, events, allowance_gb, overage_gb, ingest_cost, storage_cost, query_cost,
                       egress_cost, overage_revenue
                FROM datalake_storage_daily ORDER BY usage_date, customer_id
                """,
            )
            counts["datalake_transfers"] = _write_query(
                conn,
                self.export_dir / "datalake_transfers.csv",
                """
                SELECT transfer_id, bucket_start, customer_id, direction, source_type, activity,
                       form_factor, os_family, device_id, batch_count, gb, scanned_gb, events,
                       data_category, device_type, sensor_version, ingest_region, upload_type, compression,
                       severity_band, storage_tier, retention_tier, integration_vendor, status,
                       request_type, initiator_type, initiator_role, result_status, time_range_bucket
                FROM datalake_transfers ORDER BY bucket_start, transfer_id
                """,
            )
            counts["datalake_queries"] = _write_query(
                conn,
                self.export_dir / "datalake_queries.csv",
                """
                SELECT query_id, queried_at, customer_id, actor, query_type, query_text, scanned_gb,
                       result_rows, duration_ms, cost_usd, origin, request_type, initiator_type,
                       initiator_role, data_category, storage_tier, result_status, time_range_bucket
                FROM datalake_queries ORDER BY queried_at, query_id
                """,
            )
            counts["payments"] = _write_query(
                conn,
                self.export_dir / "payments.csv",
                """
                SELECT payment_id, invoice_id, payment_date, amount, currency
                FROM payments ORDER BY payment_date, payment_id
                """,
            )
            counts["device_daily_uploads"] = _write_query(
                conn,
                self.export_dir / "device_daily_uploads.csv",
                """
                SELECT upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
                FROM device_daily_uploads ORDER BY upload_date, device_id, uploaded_at
                """,
            )
        return counts


def _write_query(conn: sqlite3.Connection, path: Path, sql: str) -> int:
    cursor = conn.execute(sql)
    headers = [item[0] for item in cursor.description]
    count = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        while True:
            rows = cursor.fetchmany(5000)
            if not rows:
                break
            writer.writerows(rows)
            count += len(rows)
    return count


def _json_line(row: tuple) -> str:
    upload_date, uploaded_at, customer_id, device_id, nbytes, events, version = row
    return (
        '{"upload_date":"%s","uploaded_at":"%s","customer_id":"%s","device_id":"%s",'
        '"bytes_uploaded":%d,"event_count":%d,"sensor_version":"%s"}\n'
        % (upload_date, uploaded_at, customer_id, device_id, nbytes, events, version)
    )


def select_customers(count: int) -> tuple[CustomerProfile, ...]:
    if count < 1 or count > 40:
        raise ValueError("customer count must be between 1 and 40")
    if count <= len(CUSTOMER_CATALOG):
        return CUSTOMER_CATALOG[:count]
    extra = []
    industries = ["Banking", "Hospital", "Retail", "Manufacturing", "Government", "Technology", "University"]
    plans = ["starter", "business", "enterprise"]
    places = [
        ("us-northeast", "United States", "Providence"),
        ("canada", "Canada", "Winnipeg"),
        ("uk", "United Kingdom", "Leeds"),
        ("eu-central", "Germany", "Leipzig"),
        ("apac", "Japan", "Fukuoka"),
        ("latam", "Chile", "Valparaíso"),
    ]
    for index in range(count - len(CUSTOMER_CATALOG)):
        industry = industries[index % len(industries)]
        region, country, city = places[index % len(places)]
        extra.append(
            CustomerProfile(
                f"tenant-{index + 1:02d}",
                f"Tenant {index + 1:02d} {industry}",
                industry,
                plans[index % len(plans)],
                region,
                country,
                city,
                200 + index * 80,
                0.8,
                "office_hours",
                40 + index * 3,
                None,
                "An extra fictional tenant generated so the catalog can grow past the named organizations.",
            )
        )
    return CUSTOMER_CATALOG + tuple(extra)


def build_fleet(catalog, scale: float, end: date) -> tuple[list[tuple], list[tuple]]:
    if not 0.001 <= scale <= 5:
        raise ValueError("device scale must be between 0.001 and 5")
    customers = []
    devices = []
    for item in catalog:
        signup = end - timedelta(days=item.signup_days_ago)
        churn = None if item.churn_days_ago is None else end - timedelta(days=item.churn_days_ago)
        status = "churned" if churn else "active"
        customer_id = item.customer_id
        industry = item.industry
        count = max(12, int(round(item.employee_count * item.device_ratio * scale)))
        slots = OS_SLOTS[industry]
        enrolled_devices = []
        for index in range(count):
            enrolled = signup + timedelta(days=(index * 21) // count)
            if enrolled > end:
                continue
            os_name = slots[index % len(slots)]
            factor = form_factor_for(os_name, index)
            device_id = f"{customer_id}-{index:05d}"
            prefix = {"Windows 11": "win", "Windows Server 2022": "srv", "macOS 14": "mac", "macOS 15": "mac", "Ubuntu 24.04": "lnx"}[
                os_name
            ]
            hostname = f"{customer_id[:6]}-{prefix}-{index:04d}"
            decommissioned = churn.isoformat() if churn and enrolled <= churn else None
            device_status = "decommissioned" if decommissioned else "enrolled"
            version = sensor_version(end if not churn else min(end, churn), index, end)
            enrolled_devices.append(
                (
                    device_id,
                    customer_id,
                    hostname,
                    os_name,
                    factor,
                    version,
                    device_status,
                    enrolled.isoformat(),
                    decommissioned,
                    enrolled.isoformat(),
                    None,
                )
            )
        customers.append(
            (
                customer_id,
                item.name,
                industry,
                item.plan,
                item.region,
                item.country,
                item.city,
                item.employee_count,
                item.description,
                len(enrolled_devices),
                signup.isoformat(),
                status,
                churn.isoformat() if churn else None,
            )
        )
        devices.extend(enrolled_devices)
    return customers, devices


def _upload_row(device, day: date, end: date, personality: str, industry: str) -> tuple | None:
    device_id, customer_id, _host, _os, factor, _version, _status, enrolled, decommissioned, *_rest = device
    if day.isoformat() < enrolled:
        return None
    if decommissioned and day.isoformat() >= decommissioned:
        return None
    outage = _crc(f"outage|{customer_id}|{day.isoformat()}") % 47 == 0
    probability = checkin_probability(personality, factor, day)
    if outage:
        probability *= 0.12
    if (_crc(f"up|{device_id}|{day.isoformat()}") % 10000) >= int(probability * 10000):
        return None
    stamp = _crc(f"ts|{device_id}|{day.isoformat()}")
    hour = 8 + (stamp % 10)
    minute = (stamp // 7) % 60
    second = (stamp // 13) % 60
    uploaded_at = f"{day.isoformat()}T{hour:02d}:{minute:02d}:{second:02d}Z"
    version = sensor_version(day, int(device_id.rsplit("-", 1)[-1]), end)
    nbytes, events = telemetry_volume(_os, factor, industry, stamp)
    return (day.isoformat(), uploaded_at, customer_id, device_id, nbytes, events, version)


def backfill(
    store: UsageStore,
    *,
    days: int,
    customer_count: int,
    device_scale: float,
    target_mb: int,
    end: date | None = None,
    progress=None,
) -> dict:
    if days < 1 or days > 3650:
        raise ValueError("backfill days must be between 1 and 3650")
    if target_mb < 0 or target_mb > 10240:
        raise ValueError("target size must be between 0 and 10240 MB")
    end = end or utc_today()
    start = end - timedelta(days=days - 1)
    customers, devices = build_fleet(select_customers(customer_count), device_scale, end)
    store.data_dir.mkdir(parents=True, exist_ok=True)
    store.upload_dir.mkdir(parents=True, exist_ok=True)
    for path in store.upload_dir.glob("*.jsonl"):
        path.unlink()
    with store.connect() as conn:
        conn.execute("PRAGMA synchronous = OFF")
        conn.execute("DELETE FROM datalake_transfers")
        conn.execute("DELETE FROM datalake_manifest")
        conn.execute("DELETE FROM datalake_queries")
        conn.execute("DELETE FROM datalake_storage_daily")
        conn.execute("DELETE FROM datalake_daily_ingest")
        conn.execute("DELETE FROM datalake_entitlements")
        conn.execute("DELETE FROM datalake_sources")
        conn.execute("DELETE FROM monthly_arr_bridge")
        conn.execute("DELETE FROM monthly_customer_arr")
        conn.execute("DELETE FROM monthly_unit_economics")
        conn.execute("DELETE FROM daily_cogs")
        conn.execute("DELETE FROM cost_assumptions")
        conn.execute("DELETE FROM payments")
        conn.execute("DELETE FROM invoices")
        conn.execute("DELETE FROM contract_seat_changes")
        conn.execute("DELETE FROM contracts")
        conn.execute("DELETE FROM customer_msp_relationships")
        conn.execute("DELETE FROM device_daily_uploads")
        conn.execute("DELETE FROM devices")
        conn.execute("DELETE FROM customers")
        conn.execute("DELETE FROM msps")
        conn.executemany(
            """
            INSERT INTO customers (
                customer_id, name, industry, plan, region, country, city, employee_count, description,
                device_count, signup_date, status, churned_date
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            customers,
        )
        conn.executemany(
            """
            INSERT INTO devices (
                device_id, customer_id, hostname, os, form_factor, sensor_version, status,
                enrolled_at, decommissioned_at, first_seen, last_seen
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            devices,
        )
        conn.executemany(
            """
            INSERT INTO msps (
                msp_id, name, msp_type, region, country, city, employee_count, services,
                partner_tier, signup_date, description
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    msp.msp_id, msp.name, msp.msp_type, msp.region, msp.country, msp.city,
                    msp.employee_count, msp.services, msp.partner_tier,
                    (end - timedelta(days=msp.signup_days_ago)).isoformat(), msp.description,
                )
                for msp in MSP_CATALOG
            ],
        )
        conn.executemany(
            """
            INSERT INTO customer_msp_relationships (
                customer_id, msp_id, relationship_type, start_date, end_date, billing
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            build_relationships(select_customers(customer_count), end),
        )
        selected = select_customers(customer_count)
        INDUSTRIES.update({item.customer_id: item.industry for item in selected})
        write_commercials(conn, selected, end)
        conn.commit()
        handles: dict[str, object] = {}
        total_rows = 0
        batch: list[tuple] = []
        day = start
        while day <= end:
            month = day.strftime("%Y-%m")
            if month not in handles:
                handles[month] = (store.upload_dir / f"uploads-{month}.jsonl").open("a", encoding="utf-8")
            handle = handles[month]
            produced = 0
            for device in devices:
                row = _upload_row(device, day, end, personality_for(device[1]), industry_for(device[1]))
                if row is None:
                    continue
                batch.append(row)
                handle.write(_json_line(row))
                produced += 1
                if len(batch) >= 5000:
                    conn.executemany(
                        """
                        INSERT INTO device_daily_uploads (
                            upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                    total_rows += len(batch)
                    batch.clear()
            if progress and (day == start or day == end or day.day == 1):
                progress(f"{day.isoformat()} check-ins {produced}")
            day += timedelta(days=1)
        if batch:
            conn.executemany(
                """
                INSERT INTO device_daily_uploads (
                    upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            total_rows += len(batch)
        for handle in handles.values():
            handle.close()
        if target_mb:
            total_rows += _pad_to_target(conn, store.upload_dir, devices, start, end, target_mb)
        conn.execute(
            """
            UPDATE devices
            SET last_seen = (
                SELECT MAX(uploaded_at) FROM device_daily_uploads u WHERE u.device_id = devices.device_id
            )
            WHERE decommissioned_at IS NULL
            """
        )
        conn.execute(
            """
            UPDATE devices
            SET status = CASE
                WHEN decommissioned_at IS NOT NULL THEN 'decommissioned'
                WHEN last_seen IS NULL THEN 'offline'
                WHEN last_seen < ? THEN 'offline'
                ELSE 'online'
            END
            """,
            ((end - timedelta(days=3)).isoformat(),),
        )
        write_datalake(conn, start, end)
        write_economics(conn, start, end)
        conn.commit()
    info = store.summary()
    info["upload_rows"] = total_rows
    info["start"] = start.isoformat()
    info["end"] = end.isoformat()
    return info


def append_today(store: UsageStore, *, end: date | None = None, progress=None) -> dict:
    end = end or utc_today()
    day = end.isoformat()
    with store.connect() as conn:
        existing_customers = conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
        if not existing_customers:
            raise ValueError("No customers yet. Run --backfill-days first.")
        already = {
            row["device_id"]
            for row in conn.execute("SELECT device_id FROM device_daily_uploads WHERE upload_date = ?", (day,))
        }
        devices = conn.execute("SELECT * FROM devices").fetchall()
        device_tuples = [
            (
                row["device_id"],
                row["customer_id"],
                row["hostname"],
                row["os"],
                row["form_factor"],
                row["sensor_version"],
                row["status"],
                row["enrolled_at"],
                row["decommissioned_at"],
                row["first_seen"],
                row["last_seen"],
            )
            for row in devices
        ]
        store.upload_dir.mkdir(parents=True, exist_ok=True)
        path = store.upload_dir / f"uploads-{end.strftime('%Y-%m')}.jsonl"
        batch = []
        with path.open("a", encoding="utf-8") as handle:
            for device in device_tuples:
                if device[0] in already:
                    continue
                row = _upload_row(device, end, end, personality_for(device[1]), industry_for(device[1]))
                if row is None:
                    continue
                batch.append(row)
                handle.write(_json_line(row))
        if batch:
            conn.executemany(
                """
                INSERT INTO device_daily_uploads (
                    upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            conn.commit()
        bounds = conn.execute("SELECT MIN(upload_date) AS start, MAX(upload_date) AS end FROM device_daily_uploads").fetchone()
        if bounds["start"] and bounds["end"]:
            window_start = date.fromisoformat(bounds["start"])
            window_end = date.fromisoformat(bounds["end"])
            write_datalake(conn, window_start, window_end)
            write_economics(conn, window_start, window_end)
        if progress:
            progress(f"{day} appended {len(batch)}")
        added = len(batch)
    info = store.summary()
    info["appended"] = added
    return info


def _pad_to_target(conn, upload_dir: Path, devices, start: date, end: date, target_mb: int) -> int:
    target = target_mb * 1024 * 1024
    if _dir_size(upload_dir) >= target or not devices:
        return 0
    path = upload_dir / "uploads-extra.jsonl"
    added = 0
    span = (end - start).days + 1
    batch = []
    with path.open("a", encoding="utf-8") as handle:
        cursor = 0
        while _dir_size(upload_dir) < target:
            device = devices[cursor % len(devices)]
            cursor += 1
            day = start + timedelta(days=cursor % span)
            row = _upload_row(device, day, end, personality_for(device[1]), industry_for(device[1]))
            if row is None:
                # Still emit an extra intra-day row so a size target can be met for always-on fleets.
                device_id, customer_id = device[0], device[1]
                stamp = _crc(f"pad|{device_id}|{cursor}")
                uploaded_at = f"{day.isoformat()}T{(stamp % 24):02d}:{(stamp // 3) % 60:02d}:00Z"
                row = (day.isoformat(), uploaded_at, customer_id, device_id, 1000 + stamp % 5000, 1, sensor_version(day, 1, end))
            line = _json_line(row)
            handle.write(line)
            batch.append(row)
            added += 1
            if len(batch) >= 8000:
                conn.executemany(
                    """
                    INSERT INTO device_daily_uploads (
                        upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                batch.clear()
                handle.flush()
            if added > 50_000_000:
                break
    if batch:
        conn.executemany(
            """
            INSERT INTO device_daily_uploads (
                upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
    return added


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for item in path.glob("*.jsonl"):
        total += item.stat().st_size
    return total


def directory_size(store: UsageStore) -> dict:
    db = store.db_path.stat().st_size if store.db_path.exists() else 0
    uploads = _dir_size(store.upload_dir)
    return {"usage_db_bytes": db, "upload_jsonl_bytes": uploads, "total_bytes": db + uploads}
