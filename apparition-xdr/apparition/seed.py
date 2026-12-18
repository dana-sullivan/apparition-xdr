"""Deterministic demo data. Inserted once, the first time the database is empty."""

from dataclasses import dataclass

from apparition.clock import hours_ago, utcnow
from apparition.config import Settings
from apparition.db import Database
from apparition.permissions import ROLES
from apparition.personas import PERSONAS
from apparition.security import hash_password
from apparition.telemetry import record_event
SEVERITIES = ("critical", "high", "medium", "low")
ALERT_STATUSES = ("open", "acknowledged", "assigned", "escalated", "closed")
INCIDENT_STATUSES = ("new", "investigating", "contained", "resolved")
HOST_STATUSES = ("online", "isolated", "offline")


@dataclass(frozen=True)
class DemoUser:
    username: str
    password: str
    display_name: str
    role: str
    api_key: str
    email: str = ""


DEMO_USERS = (
    DemoUser("admin", "ApparitionAdmin!24", "Demo Admin", "admin", "hk_demo_admin_7f3a9c2e1b84", "admin@apparition.example"),
    DemoUser("analyst", "ApparitionAnalyst!24", "Demo Analyst", "analyst", "hk_demo_analyst_4e8d1a6c0f52", "analyst@apparition.example"),
    DemoUser("viewer", "ApparitionViewer!24", "Demo Viewer", "viewer", "hk_demo_viewer_9b2c5e7d3a16", "viewer@apparition.example"),
)

HOSTS = (
    ("wkstn-finance-04", "10.24.10.14", "macOS 14", "online", "high", "1.6.2", 0.2),
    ("wkstn-finance-11", "10.24.10.22", "macOS 15", "online", "medium", "1.6.2", 0.4),
    ("wkstn-legal-02", "10.24.10.31", "Windows 11", "online", "medium", "1.6.1", 1.2),
    ("wkstn-design-07", "10.24.10.48", "macOS 14", "isolated", "high", "1.6.2", 0.3),
    ("ltp-exec-01", "10.24.10.8", "macOS 15", "online", "high", "1.6.2", 0.1),
    ("wkstn-hr-09", "10.24.10.61", "Windows 11", "offline", "low", "1.5.9", 30),
    ("wkstn-it-03", "10.24.10.19", "Ubuntu 24.04", "online", "low", "1.6.2", 2),
    ("wkstn-sales-15", "10.24.10.77", "macOS 13", "online", "low", "1.6.0", 3),
    ("srv-mail-01", "10.24.20.10", "Ubuntu 22.04", "online", "critical", "1.6.2", 0.1),
    ("srv-files-02", "10.24.20.12", "Windows Server 2022", "online", "high", "1.6.2", 0.2),
    ("srv-vpn-01", "10.24.20.21", "Ubuntu 24.04", "online", "medium", "1.6.2", 0.5),
    ("srv-build-03", "10.24.20.33", "Ubuntu 24.04", "online", "low", "1.6.1", 1),
    ("srv-dc-01", "10.24.20.5", "Windows Server 2022", "online", "critical", "1.6.2", 0.2),
    ("pos-store-18", "10.24.40.18", "Windows 11", "online", "medium", "1.6.0", 4),
)

FEATURED_ALERTS = (
    {
        "title": "Mailbox forwarding rule on srv-mail-01",
        "severity": "critical",
        "status": "open",
        "host": "srv-mail-01",
        "assignee": None,
        "detection": "Mailbox rule change",
        "summary": "A mailbox rule on this host forwards messages outside the usual pattern.",
        "hours": 2,
        "note": None,
    },
    {
        "title": "Mass file rename on wkstn-design-07",
        "severity": "high",
        "status": "open",
        "host": "wkstn-design-07",
        "assignee": None,
        "detection": "Mass file rename",
        "summary": "A large burst of file renames was reported on the design workstation.",
        "hours": 5,
        "note": None,
    },
    {
        "title": "New local administrator on srv-dc-01",
        "severity": "critical",
        "status": "acknowledged",
        "host": "srv-dc-01",
        "assignee": "analyst",
        "detection": "New local administrator",
        "summary": "A new local administrator account was reported on the directory host.",
        "hours": 26,
        "note": "Acknowledged during morning triage.",
    },
    {
        "title": "Unexpected remote shell on ltp-exec-01",
        "severity": "high",
        "status": "assigned",
        "host": "ltp-exec-01",
        "assignee": "analyst",
        "detection": "Unexpected remote shell",
        "summary": "A remote shell was reported outside the usual administration window.",
        "hours": 8,
        "note": "Assigned to the demo analyst.",
    },
    {
        "title": "Sensitive share enumeration on srv-files-02",
        "severity": "medium",
        "status": "escalated",
        "host": "srv-files-02",
        "assignee": "admin",
        "detection": "Sensitive share enumeration",
        "summary": "A file share holding payroll folders was enumerated.",
        "hours": 50,
        "note": "Escalated for a simulated review.",
    },
    {
        "title": "Anomalous lookup volume on wkstn-it-03",
        "severity": "low",
        "status": "closed",
        "host": "wkstn-it-03",
        "assignee": None,
        "detection": "Anomalous DNS lookup volume",
        "summary": "Name lookups from the IT workstation ran well above the usual volume.",
        "hours": 90,
        "note": "Closed as a known inventory script.",
    },
    {
        "title": "After-hours process start on srv-build-03",
        "severity": "medium",
        "status": "open",
        "host": "srv-build-03",
        "assignee": None,
        "detection": "After-hours process start",
        "summary": "A process started on the build server outside the normal window.",
        "hours": 6,
        "note": None,
    },
    {
        "title": "Burst of failed sign-ins on srv-vpn-01",
        "severity": "high",
        "status": "open",
        "host": "srv-vpn-01",
        "assignee": None,
        "detection": "Burst of failed sign-ins",
        "summary": "The VPN host reported a short burst of failed sign-ins.",
        "hours": 0.4,
        "note": None,
    },
)

GENERATED = (
    ("Rare sign-in location", "medium"),
    ("Unsigned binary execution", "high"),
    ("Unexpected scheduled task", "medium"),
    ("Sensitive file access burst", "high"),
    ("Unusual archive creation", "low"),
    ("After-hours authentication", "medium"),
    ("New persistence point", "high"),
    ("Rare outbound destination", "critical"),
)

INCIDENTS = (
    {
        "title": "Forwarding rule on the mail host",
        "severity": "high",
        "status": "investigating",
        "owner": "analyst",
        "summary": "Triage case for the mailbox rule on srv-mail-01. No live mailbox was queried.",
        "hours": 2,
        "notes": (
            ("analyst", "Opened a simulated case and linked the mail host alert."),
            ("analyst", "No live mailbox was queried. This note is fixture text."),
        ),
    },
    {
        "title": "Directory admin membership",
        "severity": "critical",
        "status": "new",
        "owner": "admin",
        "summary": "A simulated alert reported a new local administrator on srv-dc-01.",
        "hours": 20,
        "notes": (("admin", "Holding for the next simulated shift."),),
    },
    {
        "title": "Design workstation held",
        "severity": "medium",
        "status": "contained",
        "owner": "analyst",
        "summary": "wkstn-design-07 is marked isolated in this console. No network control was applied.",
        "hours": 5,
        "notes": (("analyst", "Isolation flag set in the simulation only."),),
    },
    {
        "title": "Build agent schedule notice",
        "severity": "low",
        "status": "resolved",
        "owner": "analyst",
        "summary": "Closed as a known after-hours build. Simulated resolution only.",
        "hours": 70,
        "notes": (("viewer", "Read the case. No changes made."),),
    },
)


def ensure_accounts(db: Database) -> int:
    """Insert any seeded account that is missing, without resetting an existing database."""
    added = 0
    now = utcnow()
    accounts = list(DEMO_USERS) + list(PERSONAS)
    for person in accounts:
        row = db.fetchone("SELECT id, email FROM users WHERE username = ?", (person.username,))
        if row is None:
            db.execute(
                """
                INSERT INTO users (
                    username, display_name, email, password_hash, role, api_key, active, created_at, msp_id
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    person.username,
                    person.display_name,
                    person.email,
                    hash_password(person.password),
                    person.role,
                    person.api_key,
                    now,
                    getattr(person, "msp_id", "") or None,
                ),
            )
            added += 1
        elif not row.get("email") and person.email:
            db.execute("UPDATE users SET email = ? WHERE id = ?", (person.email, row["id"]))
        msp_id = getattr(person, "msp_id", "") or None
        if msp_id:
            db.execute("UPDATE users SET msp_id = ? WHERE username = ?", (msp_id, person.username))
    return added


def seed_if_empty(db: Database, settings: Settings) -> bool:
    existing = db.fetchone("SELECT COUNT(*) AS c FROM users")
    if existing and existing["c"]:
        return False
    _insert_world(db)
    _seed_events(db, settings)
    return True


def _insert_world(db: Database) -> None:
    now = utcnow()
    with db.transaction() as conn:
        user_ids = {}
        for person in DEMO_USERS:
            cursor = conn.execute(
                """
                INSERT INTO users (
                    username, display_name, email, password_hash, role, api_key, active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    person.username,
                    person.display_name,
                    person.email,
                    hash_password(person.password),
                    person.role,
                    person.api_key,
                    now,
                ),
            )
            user_ids[person.username] = int(cursor.lastrowid)

        host_ids = {}
        for hostname, ip, os_name, status, risk, agent, age in HOSTS:
            cursor = conn.execute(
                """
                INSERT INTO hosts (
                    hostname, ip, os, status, risk, agent_version, last_seen
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (hostname, ip, os_name, status, risk, agent, hours_ago(age)),
            )
            host_ids[hostname] = int(cursor.lastrowid)

        for item in FEATURED_ALERTS:
            created = hours_ago(item["hours"])
            conn.execute(
                """
                INSERT INTO alerts (
                    title, severity, status, summary, detection_name, host_id, assignee_id,
                    last_note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["title"],
                    item["severity"],
                    item["status"],
                    item["summary"],
                    item["detection"],
                    host_ids[item["host"]],
                    user_ids.get(item["assignee"]) if item["assignee"] else None,
                    item["note"],
                    created,
                    created,
                ),
            )

        hosts_for_fill = [item[0] for item in HOSTS if item[3] != "offline"]
        for index, hostname in enumerate(hosts_for_fill):
            detection, severity = GENERATED[index % len(GENERATED)]
            created = hours_ago(3 + index * 9)
            status = "open" if index % 5 else "acknowledged"
            conn.execute(
                """
                INSERT INTO alerts (
                    title, severity, status, summary, detection_name, host_id, assignee_id,
                    last_note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)
                """,
                (
                    f"{detection} on {hostname}",
                    severity,
                    status,
                    f"{detection} was reported on {hostname}. No live inspection was performed.",
                    detection,
                    host_ids[hostname],
                    created,
                    created,
                ),
            )

        for item in INCIDENTS:
            created = hours_ago(item["hours"])
            cursor = conn.execute(
                """
                INSERT INTO incidents (title, severity, status, summary, owner_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["title"],
                    item["severity"],
                    item["status"],
                    item["summary"],
                    user_ids[item["owner"]],
                    created,
                    created,
                ),
            )
            incident_id = int(cursor.lastrowid)
            for offset, (author, body) in enumerate(item["notes"], start=1):
                conn.execute(
                    """
                    INSERT INTO incident_notes (incident_id, author_id, body, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (incident_id, user_ids[author], body, hours_ago(max(item["hours"] - offset, 0.1))),
                )


def _seed_events(db: Database, settings: Settings) -> None:
    samples = (
        ("analyst", "ui", "page.view", "/alerts", "success", {"seed": True}),
        ("analyst", "ui", "alert.list", "alert:*", "success", {"seed": True, "count": 8}),
        ("analyst", "ui", "alert.acknowledge", "alert:3", "success", {"seed": True, "status": "acknowledged"}),
        ("analyst", "ui", "host.isolate", "host:wkstn-design-07", "success", {"seed": True, "status": "isolated"}),
        ("analyst", "api", "host.scan", "host:srv-mail-01", "success", {"seed": True, "mode": "simulated"}),
        ("admin", "api", "host.forensics", "host:ltp-exec-01", "success", {"seed": True, "files_collected": 0}),
        ("admin", "ui", "incident.create", "incident:2", "success", {"seed": True}),
        ("analyst", "ui", "incident.note", "incident:1", "success", {"seed": True}),
        ("viewer", "ui", "permission.denied", "/api/v1/alerts/1/acknowledge", "denied", {"seed": True, "role": "viewer"}),
        ("analyst", "ui", "alert.close", "alert:6", "success", {"seed": True, "status": "closed"}),
        ("admin", "api", "user.list", "user:*", "success", {"seed": True, "auth_method": "api_key"}),
        ("anonymous", "api", "auth.login", "user:analyst", "failure", {"seed": True, "reason": "invalid_credentials"}),
    )
    for index, (actor, source, action, target, result, details) in enumerate(samples):
        record_event(
            db,
            settings,
            actor=actor,
            source=source,
            source_ip="127.0.0.1",
            user_agent="apparition-seed/1.0",
            action=action,
            target=target,
            result=result,
            session_id="seed",
            request_id=f"seed-{index:02d}",
            details=details,
            timestamp=hours_ago(6 - index * 0.35),
        )
