"""State changes for the simulation. These functions never touch a network or a real host."""

import json
import re
from datetime import datetime, timedelta, timezone

from apparition.clock import expires_in, utcnow
from apparition.db import Database
from apparition.errors import APIError
from apparition.security import (
    DUMMY_HASH,
    hash_password,
    new_api_key,
    new_public_id,
    new_session_token,
    verify_password,
)
from apparition.permissions import ADMIN_ROLES, ASSIGNABLE_ROLES, ROLES, role_label
from apparition.seed import ALERT_STATUSES, HOST_STATUSES, INCIDENT_STATUSES, SEVERITIES

ALERT_TRANSITIONS = {
    "open": {"acknowledged", "assigned", "escalated", "closed"},
    "acknowledged": {"assigned", "escalated", "closed"},
    "assigned": {"acknowledged", "escalated", "closed"},
    "escalated": {"assigned", "closed"},
    "closed": set(),
}


def _loads(value):
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {"mode": "simulated", "summary": str(value)}


def public_user(row: dict, *, include_key: bool) -> dict:
    data = {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "role_label": role_label(row["role"]),
        "email": row.get("email"),
        "active": bool(row["active"]),
        "created_at": row["created_at"],
        "last_login_at": row.get("last_login_at"),
    }
    if include_key:
        data["api_key"] = row["api_key"]
    return data


def public_alert(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "severity": row["severity"],
        "status": row["status"],
        "summary": row["summary"],
        "detection_name": row["detection_name"],
        "host_id": row["host_id"],
        "hostname": row.get("hostname"),
        "assignee_id": row["assignee_id"],
        "assignee": row.get("assignee"),
        "last_note": row["last_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "simulated": True,
    }


def public_host(row: dict) -> dict:
    return {
        "id": row["id"],
        "hostname": row["hostname"],
        "ip": row["ip"],
        "os": row["os"],
        "status": row["status"],
        "risk": row["risk"],
        "agent_version": row["agent_version"],
        "last_seen": row["last_seen"],
        "last_scan": _loads(row.get("last_scan_result")),
        "last_forensics": _loads(row.get("last_forensics_result")),
        "open_alert_count": row.get("open_alert_count", 0),
        "simulated": True,
    }


def public_incident(row: dict, notes: list[dict] | None = None) -> dict:
    data = {
        "id": row["id"],
        "title": row["title"],
        "severity": row["severity"],
        "status": row["status"],
        "summary": row["summary"],
        "owner_id": row["owner_id"],
        "owner": row.get("owner"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "note_count": row.get("note_count", len(notes or [])),
        "simulated": True,
    }
    if notes is not None:
        data["notes"] = notes
    return data


def authenticate(db: Database, username: str, password: str) -> dict | None:
    row = db.fetchone("SELECT * FROM users WHERE username = ?", (username.strip(),))
    if row is None:
        verify_password(password, DUMMY_HASH)
        return None
    valid = verify_password(password, row["password_hash"])
    if not valid or not row["active"]:
        return None
    return public_user(row, include_key=False)


def create_session(db: Database, user_id: int, hours: int) -> dict:
    token = new_session_token()
    public_id = new_public_id()
    created = utcnow()
    expires = expires_in(hours)
    db.execute(
        """
        INSERT INTO sessions (token, public_id, user_id, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (token, public_id, user_id, created, expires),
    )
    return {"token": token, "public_id": public_id, "expires_at": expires}


def revoke_session(db: Database, token: str) -> bool:
    row = db.fetchone("SELECT token FROM sessions WHERE token = ?", (token,))
    if not row:
        return False
    db.execute("DELETE FROM sessions WHERE token = ?", (token,))
    return True


def user_by_token(db: Database, token: str) -> dict | None:
    if not token:
        return None
    with db.transaction() as conn:
        row = conn.execute(
            """
            SELECT s.public_id, s.expires_at, u.id, u.username, u.display_name,
                   u.role, u.active, u.created_at, u.msp_id
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if row is None:
            return None
        if (not row["active"]) or row["expires_at"] < utcnow():
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            return None
        return {
            "id": row["id"],
            "username": row["username"],
            "display_name": row["display_name"],
            "role": row["role"],
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "public_id": row["public_id"],
            "msp_id": row["msp_id"],
        }


def user_by_api_key(db: Database, api_key: str) -> dict | None:
    if not api_key:
        return None
    row = db.fetchone(
        """
        SELECT id, username, display_name, role, active, created_at, msp_id
        FROM users WHERE api_key = ? AND active = 1
        """,
        (api_key,),
    )
    return row


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_alerts(db: Database, status: str | None, severity: str | None, q: str | None) -> list[dict]:
    if status and status not in ALERT_STATUSES:
        raise APIError(422, "invalid", "Unknown alert status")
    if severity and severity not in SEVERITIES:
        raise APIError(422, "invalid", "Unknown severity")
    if q is not None and len(q) > 100:
        raise APIError(422, "invalid", "Search text is too long")
    clauses = []
    params: list = []
    if status:
        clauses.append("a.status = ?")
        params.append(status)
    if severity:
        clauses.append("a.severity = ?")
        params.append(severity)
    if q:
        clauses.append(
            "(a.title LIKE ? ESCAPE '\\' OR a.detection_name LIKE ? ESCAPE '\\' OR IFNULL(h.hostname, '') LIKE ? ESCAPE '\\')"
        )
        pattern = _like(q)
        params.extend([pattern, pattern, pattern])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = db.fetchall(
        f"""
        SELECT a.*, h.hostname AS hostname, u.username AS assignee
        FROM alerts a
        LEFT JOIN hosts h ON h.id = a.host_id
        LEFT JOIN users u ON u.id = a.assignee_id
        {where}
        ORDER BY CASE a.severity
            WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
            a.updated_at DESC
        """,
        tuple(params),
    )
    return [public_alert(row) for row in rows]


def get_alert(db: Database, alert_id: int) -> dict:
    row = db.fetchone(
        """
        SELECT a.*, h.hostname AS hostname, u.username AS assignee
        FROM alerts a
        LEFT JOIN hosts h ON h.id = a.host_id
        LEFT JOIN users u ON u.id = a.assignee_id
        WHERE a.id = ?
        """,
        (alert_id,),
    )
    if row is None:
        raise APIError(404, "not_found", "Alert not found")
    return public_alert(row)


def _set_alert(db: Database, alert_id: int, status: str, assignee_id: int | None, note: str | None) -> dict:
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        if row is None:
            raise APIError(404, "not_found", "Alert not found")
        if status not in ALERT_TRANSITIONS.get(row["status"], set()):
            raise APIError(409, "conflict", f"Cannot move an alert from {row['status']} to {status}")
        chosen_assignee = row["assignee_id"]
        if status == "assigned":
            if assignee_id is None:
                raise APIError(422, "invalid", "assignee_id is required")
            user = conn.execute(
                "SELECT id, role, active FROM users WHERE id = ?",
                (assignee_id,),
            ).fetchone()
            if user is None or not user["active"] or user["role"] not in ASSIGNABLE_ROLES:
                raise APIError(422, "invalid", "Assignee must be an active responder or analyst")
            chosen_assignee = assignee_id
        chosen_note = note if note else row["last_note"]
        conn.execute(
            """
            UPDATE alerts
            SET status = ?, assignee_id = ?, last_note = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, chosen_assignee, chosen_note, utcnow(), alert_id),
        )
    return get_alert(db, alert_id)


def acknowledge_alert(db: Database, alert_id: int) -> dict:
    return _set_alert(db, alert_id, "acknowledged", None, None)


def assign_alert(db: Database, alert_id: int, assignee_id: int) -> dict:
    return _set_alert(db, alert_id, "assigned", assignee_id, None)


def escalate_alert(db: Database, alert_id: int, note: str | None) -> dict:
    return _set_alert(db, alert_id, "escalated", None, note)


def close_alert(db: Database, alert_id: int, reason: str | None) -> dict:
    return _set_alert(db, alert_id, "closed", None, reason)


def list_hosts(db: Database) -> list[dict]:
    rows = db.fetchall(
        """
        SELECT h.*,
            (SELECT COUNT(*) FROM alerts a
             WHERE a.host_id = h.id AND a.status != 'closed') AS open_alert_count
        FROM hosts h
        ORDER BY CASE h.risk
            WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END,
            h.hostname
        """
    )
    return [public_host(row) for row in rows]


def get_host(db: Database, host_id: int) -> dict:
    row = db.fetchone(
        """
        SELECT h.*,
            (SELECT COUNT(*) FROM alerts a
             WHERE a.host_id = h.id AND a.status != 'closed') AS open_alert_count
        FROM hosts h WHERE h.id = ?
        """,
        (host_id,),
    )
    if row is None:
        raise APIError(404, "not_found", "Host not found")
    return public_host(row)


def _host_row(conn, host_id: int):
    row = conn.execute("SELECT * FROM hosts WHERE id = ?", (host_id,)).fetchone()
    if row is None:
        raise APIError(404, "not_found", "Host not found")
    return row


def isolate_host(db: Database, host_id: int) -> dict:
    with db.transaction() as conn:
        row = _host_row(conn, host_id)
        if row["status"] == "offline":
            raise APIError(409, "conflict", "Offline hosts cannot be isolated in this simulation")
        if row["status"] == "isolated":
            raise APIError(409, "conflict", "Host is already isolated")
        if row["status"] not in HOST_STATUSES:
            raise APIError(409, "conflict", "Host cannot be isolated")
        conn.execute("UPDATE hosts SET status = 'isolated' WHERE id = ?", (host_id,))
    return get_host(db, host_id)


def release_host(db: Database, host_id: int) -> dict:
    with db.transaction() as conn:
        row = _host_row(conn, host_id)
        if row["status"] != "isolated":
            raise APIError(409, "conflict", "Host is not isolated")
        conn.execute("UPDATE hosts SET status = 'online' WHERE id = ?", (host_id,))
    return get_host(db, host_id)


def _canned_scan(row) -> dict:
    # Canned result. This does not open a socket or inspect a machine.
    if row["risk"] in {"high", "critical"}:
        summary = "Simulated scan finished. One placeholder notice matches an open alert already in this console."
        findings = 1
    else:
        summary = "Simulated scan finished. No placeholder notices were added."
        findings = 0
    return {
        "mode": "simulated",
        "findings": findings,
        "summary": summary,
        "completed_at": utcnow(),
    }


def record_scan(db: Database, host_id: int) -> dict:
    with db.transaction() as conn:
        row = _host_row(conn, host_id)
        if row["status"] == "offline":
            raise APIError(409, "conflict", "Offline hosts are not scanned in this simulation")
        result = _canned_scan(row)
        conn.execute(
            "UPDATE hosts SET last_scan_at = ?, last_scan_result = ? WHERE id = ?",
            (result["completed_at"], json.dumps(result), host_id),
        )
    return get_host(db, host_id)


def record_forensics(db: Database, host_id: int) -> dict:
    with db.transaction() as conn:
        row = _host_row(conn, host_id)
        if row["status"] == "offline":
            raise APIError(409, "conflict", "Offline hosts have no simulated forensic note")
        completed = utcnow()
        result = {
            "mode": "simulated",
            "bundle_id": f"SIM-{host_id:04d}",
            "files_collected": 0,
            "summary": "Placeholder forensic note recorded. No files were read from any machine.",
            "completed_at": completed,
        }
        conn.execute(
            "UPDATE hosts SET last_forensics_at = ?, last_forensics_result = ? WHERE id = ?",
            (completed, json.dumps(result), host_id),
        )
    return get_host(db, host_id)


def list_incidents(db: Database) -> list[dict]:
    rows = db.fetchall(
        """
        SELECT i.*, u.username AS owner,
            (SELECT COUNT(*) FROM incident_notes n WHERE n.incident_id = i.id) AS note_count
        FROM incidents i
        LEFT JOIN users u ON u.id = i.owner_id
        ORDER BY i.updated_at DESC
        """
    )
    return [public_incident(row) for row in rows]


def _notes_for(db: Database, incident_id: int) -> list[dict]:
    rows = db.fetchall(
        """
        SELECT n.id, n.author_id, n.body, n.created_at, u.username AS author
        FROM incident_notes n
        JOIN users u ON u.id = n.author_id
        WHERE n.incident_id = ?
        ORDER BY n.id
        """,
        (incident_id,),
    )
    return [
        {
            "id": row["id"],
            "author_id": row["author_id"],
            "author": row["author"],
            "body": row["body"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def get_incident(db: Database, incident_id: int) -> dict:
    row = db.fetchone(
        """
        SELECT i.*, u.username AS owner,
            (SELECT COUNT(*) FROM incident_notes n WHERE n.incident_id = i.id) AS note_count
        FROM incidents i
        LEFT JOIN users u ON u.id = i.owner_id
        WHERE i.id = ?
        """,
        (incident_id,),
    )
    if row is None:
        raise APIError(404, "not_found", "Incident not found")
    return public_incident(row, _notes_for(db, incident_id))


def create_incident(db: Database, *, title: str, severity: str, summary: str, owner_id: int) -> dict:
    title = title.strip()
    summary = summary.strip()
    if len(title) < 3 or len(title) > 160:
        raise APIError(422, "invalid", "Title must be 3 to 160 characters")
    if severity not in SEVERITIES:
        raise APIError(422, "invalid", "Unknown severity")
    if not summary or len(summary) > 2000:
        raise APIError(422, "invalid", "Summary is required and must be under 2000 characters")
    now = utcnow()
    incident_id = db.execute(
        """
        INSERT INTO incidents (title, severity, status, summary, owner_id, created_at, updated_at)
        VALUES (?, ?, 'new', ?, ?, ?, ?)
        """,
        (title, severity, summary, owner_id, now, now),
    )
    return get_incident(db, incident_id)


def update_incident(
    db: Database,
    incident_id: int,
    *,
    title: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    summary: str | None = None,
    owner_id: int | None = None,
) -> dict:
    if all(value is None for value in (title, severity, status, summary, owner_id)):
        raise APIError(422, "invalid", "Nothing to update")
    if status is not None and status not in INCIDENT_STATUSES:
        raise APIError(422, "invalid", "Unknown incident status")
    if severity is not None and severity not in SEVERITIES:
        raise APIError(422, "invalid", "Unknown severity")
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if row is None:
            raise APIError(404, "not_found", "Incident not found")
        if owner_id is not None:
            owner = conn.execute("SELECT id FROM users WHERE id = ? AND active = 1", (owner_id,)).fetchone()
            if owner is None:
                raise APIError(422, "invalid", "Owner must be an active user")
        new_title = title.strip() if title is not None else row["title"]
        if len(new_title) < 3 or len(new_title) > 160:
            raise APIError(422, "invalid", "Title must be 3 to 160 characters")
        new_summary = summary.strip() if summary is not None else row["summary"]
        if not new_summary or len(new_summary) > 2000:
            raise APIError(422, "invalid", "Summary is required and must be under 2000 characters")
        conn.execute(
            """
            UPDATE incidents
            SET title = ?, severity = ?, status = ?, summary = ?, owner_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                severity or row["severity"],
                status or row["status"],
                new_summary,
                owner_id if owner_id is not None else row["owner_id"],
                utcnow(),
                incident_id,
            ),
        )
    return get_incident(db, incident_id)


def add_note(db: Database, incident_id: int, author_id: int, body: str) -> dict:
    text = body.strip()
    if not text or len(text) > 2000:
        raise APIError(422, "invalid", "Note must be 1 to 2000 characters")
    with db.transaction() as conn:
        row = conn.execute("SELECT id FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if row is None:
            raise APIError(404, "not_found", "Incident not found")
        now = utcnow()
        conn.execute(
            "INSERT INTO incident_notes (incident_id, author_id, body, created_at) VALUES (?, ?, ?, ?)",
            (incident_id, author_id, text, now),
        )
        conn.execute("UPDATE incidents SET updated_at = ? WHERE id = ?", (now, incident_id))
    return get_incident(db, incident_id)


def list_users(db: Database, *, include_key: bool) -> list[dict]:
    rows = db.fetchall(
        """
        SELECT id, username, display_name, email, role, api_key, active, created_at, last_login_at
        FROM users ORDER BY username
        """
    )
    return [public_user(row, include_key=include_key) for row in rows]


def list_directory(db: Database) -> list[dict]:
    marks = ",".join("?" for _ in ASSIGNABLE_ROLES)
    rows = db.fetchall(
        f"""
        SELECT id, username, display_name, role
        FROM users
        WHERE active = 1 AND role IN ({marks})
        ORDER BY username
        """,
        ASSIGNABLE_ROLES,
    )
    return [dict(row) for row in rows]


def touch_last_login(db: Database, user_id: int) -> None:
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (utcnow(), user_id))


def people_overview(db: Database) -> list[dict]:
    rows = db.fetchall(
        """
        SELECT u.id, u.username, u.display_name, u.email, u.role, u.active,
            COALESCE(
                u.last_login_at,
                (SELECT MAX(timestamp) FROM telemetry_events t
                 WHERE t.actor = u.username AND t.action = 'auth.login' AND t.result = 'success')
            ) AS last_login_at,
            (SELECT COUNT(*) FROM telemetry_events t WHERE t.actor = u.username) AS activity_count,
            (SELECT COUNT(*) FROM telemetry_events t
             WHERE t.actor = u.username AND t.action = 'auth.login' AND t.result = 'success') AS login_count
        FROM users u
        ORDER BY u.display_name
        """
    )
    people = []
    for row in rows:
        people.append(
            {
                "id": row["id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "email": row.get("email"),
                "role": row["role"],
                "role_label": role_label(row["role"]),
                "active": bool(row["active"]),
                "last_login_at": row.get("last_login_at"),
                "activity_count": row["activity_count"],
                "login_count": row["login_count"],
            }
        )
    return people


def login_history(db: Database, username: str, limit: int = 12) -> list[dict]:
    from apparition.telemetry import query_events

    rows, _total = query_events(db, actor=username, action="auth.login", limit=limit)
    return rows


def create_user(db: Database, *, username: str, display_name: str, password: str, role: str, email: str | None = None) -> dict:
    username = username.strip()
    display_name = display_name.strip()
    if not re.fullmatch(r"[a-z0-9_-]{3,32}", username):
        raise APIError(422, "invalid", "Username must be 3 to 32 characters: a-z, 0-9, _ or -")
    if role not in ROLES:
        raise APIError(422, "invalid", "Unknown role")
    if len(password) < 8 or len(password) > 200:
        raise APIError(422, "invalid", "Password must be 8 to 200 characters")
    if not display_name or len(display_name) > 80:
        raise APIError(422, "invalid", "Display name is required")
    existing = db.fetchone("SELECT id FROM users WHERE username = ?", (username,))
    if existing:
        raise APIError(409, "conflict", "That username already exists")
    api_key = new_api_key()
    user_id = db.execute(
        """
        INSERT INTO users (username, display_name, email, password_hash, role, api_key, active, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (username, display_name, (email or "").strip() or None, hash_password(password), role, api_key, utcnow()),
    )
    row = db.fetchone(
        """
        SELECT id, username, display_name, email, role, api_key, active, created_at, last_login_at
        FROM users WHERE id = ?
        """,
        (user_id,),
    )
    return public_user(row, include_key=True)


def update_user(
    db: Database,
    user_id: int,
    actor_id: int,
    *,
    display_name: str | None = None,
    role: str | None = None,
    active: bool | None = None,
) -> dict:
    if display_name is None and role is None and active is None:
        raise APIError(422, "invalid", "Nothing to update")
    if role is not None and role not in ROLES:
        raise APIError(422, "invalid", "Unknown role")
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise APIError(404, "not_found", "User not found")
        if user_id == actor_id and (role is not None or active is not None):
            raise APIError(409, "conflict", "You cannot change your own role or active flag")
        new_role = role if role is not None else row["role"]
        new_active = int(bool(active)) if active is not None else int(row["active"])
        new_name = row["display_name"] if display_name is None else display_name.strip()
        if not new_name or len(new_name) > 80:
            raise APIError(422, "invalid", "Display name is required")
        if row["role"] in ADMIN_ROLES and row["active"] and (new_role not in ADMIN_ROLES or not new_active):
            marks = ",".join("?" for _ in ADMIN_ROLES)
            others = conn.execute(
                f"SELECT COUNT(*) AS c FROM users WHERE role IN ({marks}) AND active = 1 AND id != ?",
                (*ADMIN_ROLES, user_id),
            ).fetchone()
            if int(others["c"]) < 1:
                raise APIError(409, "conflict", "The last active admin cannot be removed")
        conn.execute(
            "UPDATE users SET display_name = ?, role = ?, active = ? WHERE id = ?",
            (new_name, new_role, new_active, user_id),
        )
    row = db.fetchone(
        """
        SELECT id, username, display_name, email, role, api_key, active, created_at, last_login_at
        FROM users WHERE id = ?
        """,
        (user_id,),
    )
    return public_user(row, include_key=True)


def rotate_api_key(db: Database, user_id: int) -> dict:
    key = new_api_key()
    with db.transaction() as conn:
        row = conn.execute("SELECT id, username FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise APIError(404, "not_found", "User not found")
        conn.execute("UPDATE users SET api_key = ? WHERE id = ?", (key, user_id))
        username = row["username"]
    return {"id": user_id, "username": username, "api_key": key}


def dashboard(db: Database) -> dict:
    alerts = list_alerts(db, None, None, None)
    hosts = list_hosts(db)
    incidents = list_incidents(db)
    open_alerts = [alert for alert in alerts if alert["status"] != "closed"]
    severity = {name: 0 for name in SEVERITIES}
    for alert in open_alerts:
        severity[alert["severity"]] = severity.get(alert["severity"], 0) + 1
    today = datetime.now(timezone.utc).date()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    chart = []
    for day in days:
        prefix = day.isoformat()
        count = sum(1 for alert in alerts if alert["created_at"].startswith(prefix))
        chart.append({"label": day.strftime("%a"), "date": prefix, "count": count})
    peak = max((item["count"] for item in chart), default=0) or 1
    for item in chart:
        item["pct"] = round(item["count"] / peak * 100) if item["count"] else 0
    return {
        "counts": {
            "open_alerts": len(open_alerts),
            "critical_open": severity["critical"],
            "isolated_hosts": sum(1 for host in hosts if host["status"] == "isolated"),
            "offline_hosts": sum(1 for host in hosts if host["status"] == "offline"),
            "online_hosts": sum(1 for host in hosts if host["status"] == "online"),
            "hosts": len(hosts),
            "open_incidents": sum(1 for item in incidents if item["status"] != "resolved"),
        },
        "severity": severity,
        "chart": chart,
        "recent_alerts": open_alerts[:6],
        "hosts": hosts,
        "recent_incidents": incidents[:4],
        "simulated": True,
    }
