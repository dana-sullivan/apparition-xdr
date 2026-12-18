"""Append-only telemetry. Nothing here opens a socket unless forwarding is configured."""

import http.client
import json
import re
import socket
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

from apparition.config import is_loopback

_IPV4 = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")

from apparition.clock import utcnow
from apparition.config import Settings
from apparition.db import Database

_file_lock = threading.Lock()
_REDACT = {"password", "api_key", "token", "secret", "authorization", "cookie"}

_ORDER = (
    "id",
    "timestamp",
    "actor",
    "source",
    "source_ip",
    "user_agent",
    "action",
    "target",
    "result",
    "session_id",
    "request_id",
    "details",
)


def clean_details(details: dict | None) -> dict:
    cleaned = {}
    for key, value in (details or {}).items():
        if str(key).lower() in _REDACT:
            cleaned[key] = "[redacted]"
        else:
            cleaned[key] = value
    encoded = json.dumps(cleaned, default=str)
    if len(encoded) > 2000:
        return {"truncated": True}
    return cleaned


def _replace(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    src.rename(dst)


def rotate_log(path: Path, backups: int) -> None:
    """Keep `backups` older files plus the new active file."""
    if not path.exists():
        return
    if backups < 1:
        path.unlink()
        return
    oldest = path.with_name(path.name + f".{backups}")
    if oldest.exists():
        oldest.unlink()
    for index in range(backups - 1, 0, -1):
        src = path.with_name(path.name + f".{index}")
        if src.exists():
            _replace(src, path.with_name(path.name + f".{index + 1}"))
    _replace(path, path.with_name(path.name + ".1"))


def append_jsonl(path: Path, event: dict, max_bytes: int, backups: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({key: event.get(key) for key in _ORDER}, ensure_ascii=False, separators=(",", ":"))
    data = (line + "\n").encode("utf-8")
    with _file_lock:
        if path.exists() and path.stat().st_size > 0 and path.stat().st_size + len(data) > max_bytes:
            rotate_log(path, backups)
        with path.open("ab") as handle:
            handle.write(data)


def _prune(conn, max_rows: int) -> None:
    row = conn.execute("SELECT COUNT(*) AS c FROM telemetry_events").fetchone()
    extra = int(row["c"]) - max_rows
    if extra > 0:
        conn.execute(
            "DELETE FROM telemetry_events WHERE id IN ("
            "SELECT id FROM telemetry_events ORDER BY id ASC LIMIT ?)",
            (extra,),
        )


def _forward_webhook(url: str, event: dict) -> None:
    """POST the event to the configured URL. Redirects are not followed."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("webhook URL must be http or https")
    payload = json.dumps(event, separators=(",", ":")).encode("utf-8")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    connection_cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    conn = connection_cls(parts.hostname, port, timeout=2)
    try:
        conn.request(
            "POST",
            path,
            body=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "apparition-simulation",
                "Content-Length": str(len(payload)),
            },
        )
        response = conn.getresponse()
        response.read(1024)
    finally:
        conn.close()


def _forward_syslog(host: str, port: int, event: dict) -> None:
    body = json.dumps(event, separators=(",", ":"), ensure_ascii=False)
    line = f"<134>1 {event.get('timestamp', '-')} apparition apparition - - - {body}"
    packet = line.encode("utf-8")[:8000]
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(1)
        sock.sendto(packet, (host, port))
    finally:
        sock.close()


def forward_event(settings: Settings, event: dict) -> None:
    """Send one event only when the operator turned forwarding on."""
    if settings.webhook_url:
        try:
            _forward_webhook(settings.webhook_url, event)
        except Exception as exc:
            print(f"apparition: webhook forward failed ({exc.__class__.__name__})", file=sys.stderr)
    if settings.syslog_host:
        try:
            _forward_syslog(settings.syslog_host, settings.syslog_port, event)
        except Exception as exc:
            print(f"apparition: syslog forward failed ({exc.__class__.__name__})", file=sys.stderr)


def record_event(
    db: Database,
    settings: Settings,
    *,
    actor: str,
    source: str,
    source_ip: str,
    user_agent: str,
    action: str,
    target: str,
    result: str,
    session_id: str,
    request_id: str,
    details: dict | None = None,
    timestamp: str | None = None,
) -> dict:
    event = {
        "timestamp": timestamp or utcnow(),
        "actor": (actor or "anonymous")[:80],
        "source": source if source in {"ui", "api"} else "api",
        "source_ip": (source_ip or "-")[:64],
        "user_agent": (user_agent or "-")[:300],
        "action": action[:80],
        "target": (target or "-")[:200],
        "result": result[:32],
        "session_id": (session_id or "-")[:80],
        "request_id": (request_id or "-")[:80],
        "details": clean_details(details),
    }
    with db.transaction() as conn:
        cursor = conn.execute(
            """
            INSERT INTO telemetry_events (
                timestamp, actor, source, source_ip, user_agent, action, target,
                result, session_id, request_id, details
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["timestamp"],
                event["actor"],
                event["source"],
                event["source_ip"],
                event["user_agent"],
                event["action"],
                event["target"],
                event["result"],
                event["session_id"],
                event["request_id"],
                json.dumps(event["details"], separators=(",", ":")),
            ),
        )
        event["id"] = int(cursor.lastrowid)
        _prune(conn, settings.telemetry_db_max_rows)
    append_jsonl(settings.telemetry_path, event, settings.telemetry_max_bytes, settings.telemetry_backups)
    forward_event(settings, event)
    return event


def _ipv4(value: str) -> bool:
    if not _IPV4.match(value):
        return False
    return all(0 <= int(part) <= 255 for part in value.split("."))


def client_ip(request) -> str:
    """Peer address. A simulated client IP is accepted only from localhost."""
    peer = request.client.host if request.client and request.client.host else "-"
    if is_loopback(peer):
        hinted = request.headers.get("x-apparition-client-ip", "").strip()
        if _ipv4(hinted):
            return hinted
    return peer


def infer_source(request, principal) -> str:
    if principal is not None and principal.auth_method == "api_key":
        return "api"
    header = request.headers.get("x-apparition-source", "").lower()
    if header == "ui":
        return "ui"
    if request.url.path.startswith("/api/"):
        return "api"
    return "ui"


def from_request(
    request,
    *,
    actor: str,
    action: str,
    target: str,
    result: str,
    session_id: str = "-",
    source: str | None = None,
    auth_method: str | None = None,
    details: dict | None = None,
) -> dict:
    merged = dict(details or {})
    if auth_method:
        merged["auth_method"] = auth_method
    return record_event(
        request.app.state.db,
        request.app.state.settings,
        actor=actor,
        source=source or infer_source(request, None),
        source_ip=client_ip(request),
        user_agent=request.headers.get("user-agent") or "-",
        action=action,
        target=target,
        result=result,
        session_id=session_id,
        request_id=getattr(request.state, "request_id", "-"),
        details=merged,
    )


def query_events(
    db: Database,
    *,
    since: str | None = None,
    until: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    result: str | None = None,
    source: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict], int]:
    clauses = []
    params: list = []
    for column, value in (
        ("timestamp >= ?", since),
        ("timestamp <= ?", until),
        ("actor = ?", actor),
        ("action = ?", action),
        ("result = ?", result),
        ("source = ?", source),
    ):
        if value:
            clauses.append(column)
            params.append(value)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    total = db.fetchone(f"SELECT COUNT(*) AS c FROM telemetry_events {where}", tuple(params))
    rows = db.fetchall(
        f"""
        SELECT * FROM telemetry_events
        {where}
        ORDER BY id DESC
        LIMIT ? OFFSET ?
        """,
        tuple(params + [limit, offset]),
    )
    return [_public_event(row) for row in rows], int(total["c"] if total else 0)


def distinct_actions(db: Database) -> list[str]:
    rows = db.fetchall("SELECT DISTINCT action FROM telemetry_events ORDER BY action")
    return [row["action"] for row in rows]


def _public_event(row: dict) -> dict:
    details = row["details"]
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except json.JSONDecodeError:
            details = {"raw": details}
    return {
        "id": row["id"],
        "timestamp": row["timestamp"],
        "actor": row["actor"],
        "source": row["source"],
        "source_ip": row["source_ip"],
        "user_agent": row["user_agent"],
        "action": row["action"],
        "target": row["target"],
        "result": row["result"],
        "session_id": row["session_id"],
        "request_id": row["request_id"],
        "details": details,
    }
