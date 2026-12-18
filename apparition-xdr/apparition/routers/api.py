import asyncio

from fastapi import APIRouter, Depends, Request

from apparition import domain
from apparition.auth import Principal, actor_name, require_capability, require_principal
from apparition.clock import parse_bound
from apparition.errors import APIError
from apparition.schemas import (
    AlertEnvelope,
    AlertListEnvelope,
    AssignRequest,
    DashboardEnvelope,
    DirectoryEnvelope,
    HealthEnvelope,
    HostEnvelope,
    HostListEnvelope,
    IncidentCreate,
    IncidentEnvelope,
    IncidentListEnvelope,
    IncidentNoteCreate,
    IncidentUpdate,
    LoginEnvelope,
    LoginRequest,
    LogoutEnvelope,
    NoteBody,
    OkUser,
    PersonListEnvelope,
    RotateEnvelope,
    TelemetryEnvelope,
    UserCreate,
    UserEnvelope,
    UserListEnvelope,
    UserUpdate,
)
from apparition.telemetry import from_request, infer_source, query_events

router = APIRouter(prefix="/api/v1")


def track(request: Request, principal: Principal, action: str, target: str, result: str, details=None) -> None:
    from_request(
        request,
        actor=principal.username,
        action=action,
        target=target,
        result=result,
        session_id=principal.session_id,
        source=infer_source(request, principal),
        auth_method=principal.auth_method,
        details=details,
    )


def run_action(request, principal, action, target, fn, detail_fn=None):
    try:
        data = fn()
    except APIError as exc:
        track(request, principal, action, target, "failure", {"code": exc.code})
        raise
    details = detail_fn(data) if detail_fn else {}
    track(request, principal, action, target, "success", details)
    return data


@router.get("/health", response_model=HealthEnvelope, tags=["meta"])
def health(request: Request):
    """Report that this process is a simulation and whether forwarding is on."""
    settings = request.app.state.settings
    from apparition import __version__

    return {
        "ok": True,
        "data": {
            "product": "Apparition XDR",
            "simulation": True,
            "version": __version__,
            "scanning": False,
            "outbound_forwarding": settings.forwarding_enabled,
            "docs": "/docs",
        },
    }


@router.post("/auth/login", response_model=LoginEnvelope, tags=["auth"])
def login(payload: LoginRequest, request: Request):
    """Exchange a username and password for a bearer session token."""
    db = request.app.state.db
    settings = request.app.state.settings
    user = domain.authenticate(db, payload.username, payload.password)
    actor = actor_name(payload.username)
    if user is None:
        from_request(
            request,
            actor=actor,
            action="auth.login",
            target=f"user:{actor}",
            result="failure",
            source="api",
            details={"reason": "invalid_credentials"},
        )
        raise APIError(401, "unauthorized", "Invalid username or password")
    session = domain.create_session(db, user["id"], settings.session_hours)
    domain.touch_last_login(db, user["id"])
    from_request(
        request,
        actor=user["username"],
        action="auth.login",
        target=f"user:{user['username']}",
        result="success",
        session_id=session["public_id"],
        source="api",
        auth_method="bearer",
    )
    return {
        "ok": True,
        "data": {"token": session["token"], "expires_at": session["expires_at"], "user": user},
    }


@router.post("/auth/logout", response_model=LogoutEnvelope, tags=["auth"])
def logout(request: Request, principal: Principal = Depends(require_principal)):
    """Revoke the bearer or cookie session used for this request."""
    token = ""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    elif request.cookies.get("apparition_session"):
        token = request.cookies.get("apparition_session", "")
    revoked = domain.revoke_session(request.app.state.db, token) if token else False
    track(request, principal, "auth.logout", f"user:{principal.username}", "success", {"revoked": revoked})
    return {"ok": True, "data": {"revoked": revoked}}


@router.get("/auth/me", response_model=OkUser, tags=["auth"])
def me(request: Request, principal: Principal = Depends(require_principal)):
    """Return the signed-in user."""
    track(request, principal, "auth.me", f"user:{principal.username}", "success")
    return {"ok": True, "data": principal.as_public()}


@router.get("/dashboard", response_model=DashboardEnvelope, tags=["dashboard"])
def get_dashboard(request: Request, principal: Principal = Depends(require_principal)):
    """Summarize simulated alerts, hosts, and incidents."""
    data = domain.dashboard(request.app.state.db)
    track(request, principal, "dashboard.view", "dashboard", "success")
    return {"ok": True, "data": data}


@router.get("/alerts", response_model=AlertListEnvelope, tags=["alerts"])
def list_alerts(
    request: Request,
    status: str | None = None,
    severity: str | None = None,
    q: str | None = None,
    principal: Principal = Depends(require_principal),
):
    """List simulated alerts."""
    rows = domain.list_alerts(request.app.state.db, status, severity, q)
    track(request, principal, "alert.list", "alert:*", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/alerts/{alert_id}", response_model=AlertEnvelope, tags=["alerts"])
def get_alert(alert_id: int, request: Request, principal: Principal = Depends(require_principal)):
    """Fetch one simulated alert."""
    try:
        alert = domain.get_alert(request.app.state.db, alert_id)
    except APIError as exc:
        track(request, principal, "alert.get", f"alert:{alert_id}", "failure", {"code": exc.code})
        raise
    track(request, principal, "alert.get", f"alert:{alert_id}", "success", {"status": alert["status"]})
    return {"ok": True, "data": alert}


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertEnvelope, tags=["alerts"])
def acknowledge_alert(alert_id: int, request: Request, principal: Principal = Depends(require_capability("alert.acknowledge"))):
    """Mark an alert acknowledged. Simulated state change only."""
    alert = run_action(
        request,
        principal,
        "alert.acknowledge",
        f"alert:{alert_id}",
        lambda: domain.acknowledge_alert(request.app.state.db, alert_id),
        lambda item: {"status": item["status"]},
    )
    return {"ok": True, "data": alert}


@router.post("/alerts/{alert_id}/assign", response_model=AlertEnvelope, tags=["alerts"])
def assign_alert(
    alert_id: int,
    payload: AssignRequest,
    request: Request,
    principal: Principal = Depends(require_capability("alert.assign")),
):
    """Assign an alert to someone who works the queue. Simulated state change only."""
    alert = run_action(
        request,
        principal,
        "alert.assign",
        f"alert:{alert_id}",
        lambda: domain.assign_alert(request.app.state.db, alert_id, payload.assignee_id),
        lambda item: {"status": item["status"], "assignee_id": item["assignee_id"]},
    )
    return {"ok": True, "data": alert}


@router.post("/alerts/{alert_id}/escalate", response_model=AlertEnvelope, tags=["alerts"])
def escalate_alert(
    alert_id: int,
    request: Request,
    payload: NoteBody | None = None,
    principal: Principal = Depends(require_capability("alert.escalate")),
):
    """Escalate an alert. Simulated state change only."""
    note = None
    if payload is not None:
        note = payload.note or payload.reason
    alert = run_action(
        request,
        principal,
        "alert.escalate",
        f"alert:{alert_id}",
        lambda: domain.escalate_alert(request.app.state.db, alert_id, note),
        lambda item: {"status": item["status"]},
    )
    return {"ok": True, "data": alert}


@router.post("/alerts/{alert_id}/close", response_model=AlertEnvelope, tags=["alerts"])
def close_alert(
    alert_id: int,
    request: Request,
    payload: NoteBody | None = None,
    principal: Principal = Depends(require_capability("alert.close")),
):
    """Close an alert. Simulated state change only."""
    reason = None
    if payload is not None:
        reason = payload.reason or payload.note
    alert = run_action(
        request,
        principal,
        "alert.close",
        f"alert:{alert_id}",
        lambda: domain.close_alert(request.app.state.db, alert_id, reason),
        lambda item: {"status": item["status"]},
    )
    return {"ok": True, "data": alert}


@router.get("/hosts", response_model=HostListEnvelope, tags=["hosts"])
def list_hosts(request: Request, principal: Principal = Depends(require_principal)):
    """List simulated endpoints."""
    rows = domain.list_hosts(request.app.state.db)
    track(request, principal, "host.list", "host:*", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/hosts/{host_id}", response_model=HostEnvelope, tags=["hosts"])
def get_host(host_id: int, request: Request, principal: Principal = Depends(require_principal)):
    """Fetch one simulated endpoint."""
    try:
        host = domain.get_host(request.app.state.db, host_id)
    except APIError as exc:
        track(request, principal, "host.get", f"host:{host_id}", "failure", {"code": exc.code})
        raise
    track(request, principal, "host.get", f"host:{host_id}", "success", {"status": host["status"]})
    return {"ok": True, "data": host}


@router.post("/hosts/{host_id}/isolate", response_model=HostEnvelope, tags=["hosts"])
def isolate_host(host_id: int, request: Request, principal: Principal = Depends(require_capability("host.contain"))):
    """Flag a host isolated. No network control is applied."""
    host = run_action(
        request,
        principal,
        "host.isolate",
        f"host:{host_id}",
        lambda: domain.isolate_host(request.app.state.db, host_id),
        lambda item: {"status": item["status"], "hostname": item["hostname"]},
    )
    return {"ok": True, "data": host}


@router.post("/hosts/{host_id}/release", response_model=HostEnvelope, tags=["hosts"])
def release_host(host_id: int, request: Request, principal: Principal = Depends(require_capability("host.contain"))):
    """Clear an isolation flag. No network control is applied."""
    host = run_action(
        request,
        principal,
        "host.release",
        f"host:{host_id}",
        lambda: domain.release_host(request.app.state.db, host_id),
        lambda item: {"status": item["status"], "hostname": item["hostname"]},
    )
    return {"ok": True, "data": host}


@router.post("/hosts/{host_id}/scan", response_model=HostEnvelope, tags=["hosts"])
async def scan_host(host_id: int, request: Request, principal: Principal = Depends(require_capability("host.scan"))):
    """Record a canned scan result. Nothing is inspected."""
    delay = request.app.state.settings.sim_delay_ms
    if delay:
        await asyncio.sleep(delay / 1000)
    host = run_action(
        request,
        principal,
        "host.scan",
        f"host:{host_id}",
        lambda: domain.record_scan(request.app.state.db, host_id),
        lambda item: {"mode": "simulated", "findings": (item.get("last_scan") or {}).get("findings", 0)},
    )
    return {"ok": True, "data": host}


@router.post("/hosts/{host_id}/forensics", response_model=HostEnvelope, tags=["hosts"])
async def forensics_host(host_id: int, request: Request, principal: Principal = Depends(require_capability("host.forensics"))):
    """Record a placeholder forensic note. No files are collected."""
    delay = request.app.state.settings.sim_delay_ms
    if delay:
        await asyncio.sleep(delay / 1000)
    host = run_action(
        request,
        principal,
        "host.forensics",
        f"host:{host_id}",
        lambda: domain.record_forensics(request.app.state.db, host_id),
        lambda item: {
            "mode": "simulated",
            "files_collected": (item.get("last_forensics") or {}).get("files_collected", 0),
        },
    )
    return {"ok": True, "data": host}


@router.get("/incidents", response_model=IncidentListEnvelope, tags=["incidents"])
def list_incidents(request: Request, principal: Principal = Depends(require_principal)):
    """List simulated incidents."""
    rows = domain.list_incidents(request.app.state.db)
    track(request, principal, "incident.list", "incident:*", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.post("/incidents", response_model=IncidentEnvelope, status_code=201, tags=["incidents"])
def create_incident(
    payload: IncidentCreate,
    request: Request,
    principal: Principal = Depends(require_capability("incident.write")),
):
    """Open a simulated incident."""
    incident = run_action(
        request,
        principal,
        "incident.create",
        "incident:new",
        lambda: domain.create_incident(
            request.app.state.db,
            title=payload.title,
            severity=payload.severity,
            summary=payload.summary,
            owner_id=principal.id,
        ),
        lambda item: {"id": item["id"], "status": item["status"]},
    )
    return {"ok": True, "data": incident}


@router.get("/incidents/{incident_id}", response_model=IncidentEnvelope, tags=["incidents"])
def get_incident(incident_id: int, request: Request, principal: Principal = Depends(require_principal)):
    """Fetch one simulated incident, including notes."""
    try:
        incident = domain.get_incident(request.app.state.db, incident_id)
    except APIError as exc:
        track(request, principal, "incident.get", f"incident:{incident_id}", "failure", {"code": exc.code})
        raise
    track(request, principal, "incident.get", f"incident:{incident_id}", "success", {"status": incident["status"]})
    return {"ok": True, "data": incident}


@router.patch("/incidents/{incident_id}", response_model=IncidentEnvelope, tags=["incidents"])
def update_incident(
    incident_id: int,
    payload: IncidentUpdate,
    request: Request,
    principal: Principal = Depends(require_capability("incident.write")),
):
    """Update a simulated incident."""
    incident = run_action(
        request,
        principal,
        "incident.update",
        f"incident:{incident_id}",
        lambda: domain.update_incident(
            request.app.state.db,
            incident_id,
            title=payload.title,
            severity=payload.severity,
            status=payload.status,
            summary=payload.summary,
            owner_id=payload.owner_id,
        ),
        lambda item: {"status": item["status"]},
    )
    return {"ok": True, "data": incident}


@router.post("/incidents/{incident_id}/notes", response_model=IncidentEnvelope, tags=["incidents"])
def add_incident_note(
    incident_id: int,
    payload: IncidentNoteCreate,
    request: Request,
    principal: Principal = Depends(require_capability("incident.note")),
):
    """Add a note to a simulated incident."""
    incident = run_action(
        request,
        principal,
        "incident.note",
        f"incident:{incident_id}",
        lambda: domain.add_note(request.app.state.db, incident_id, principal.id, payload.body),
        lambda item: {"note_count": item["note_count"]},
    )
    return {"ok": True, "data": incident}


@router.get("/directory", response_model=DirectoryEnvelope, tags=["users"])
def directory(request: Request, principal: Principal = Depends(require_principal)):
    """List analysts and admins who can own work. No secrets."""
    rows = domain.list_directory(request.app.state.db)
    track(request, principal, "directory.list", "user:*", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/people", response_model=PersonListEnvelope, tags=["users"])
def list_people(request: Request, principal: Principal = Depends(require_principal)):
    """Roles, last login, and activity counts. No API keys."""
    rows = domain.people_overview(request.app.state.db)
    track(request, principal, "people.list", "user:*", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/people/{username}/logins", response_model=TelemetryEnvelope, tags=["users"])
def person_logins(username: str, request: Request, principal: Principal = Depends(require_principal)):
    """Recent login successes and failures for one username."""
    rows = domain.login_history(request.app.state.db, username, limit=20)
    track(request, principal, "people.logins", f"user:{username}", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows), "total": len(rows), "limit": 20, "offset": 0}}


@router.get("/users", response_model=UserListEnvelope, tags=["users"])
def list_users(request: Request, principal: Principal = Depends(require_capability("users.write"))):
    """List users, including API keys. Admin only."""
    rows = domain.list_users(request.app.state.db, include_key=True)
    track(request, principal, "user.list", "user:*", "success", {"count": len(rows)})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.post("/users", response_model=UserEnvelope, status_code=201, tags=["users"])
def create_user(payload: UserCreate, request: Request, principal: Principal = Depends(require_capability("users.write"))):
    """Create a local user and a demo API key. Admin only."""
    user = run_action(
        request,
        principal,
        "user.create",
        f"user:{payload.username}",
        lambda: domain.create_user(
            request.app.state.db,
            username=payload.username,
            display_name=payload.display_name,
            password=payload.password,
            role=payload.role,
            email=payload.email,
        ),
        lambda item: {"role": item["role"], "username": item["username"]},
    )
    return {"ok": True, "data": user}


@router.patch("/users/{user_id}", response_model=UserEnvelope, tags=["users"])
def update_user(
    user_id: int,
    payload: UserUpdate,
    request: Request,
    principal: Principal = Depends(require_capability("users.write")),
):
    """Change a user's display name, role, or active flag. Platform admins only."""
    user = run_action(
        request,
        principal,
        "user.update",
        f"user:{user_id}",
        lambda: domain.update_user(
            request.app.state.db,
            user_id,
            principal.id,
            display_name=payload.display_name,
            role=payload.role,
            active=payload.active,
        ),
        lambda item: {"role": item["role"], "active": item["active"]},
    )
    return {"ok": True, "data": user}


@router.post("/users/{user_id}/rotate-key", response_model=RotateEnvelope, tags=["users"])
def rotate_key(user_id: int, request: Request, principal: Principal = Depends(require_capability("users.write"))):
    """Replace a user's API key. The new key is returned once and is not written to telemetry."""
    data = run_action(
        request,
        principal,
        "user.rotate_key",
        f"user:{user_id}",
        lambda: domain.rotate_api_key(request.app.state.db, user_id),
        lambda item: {"username": item["username"]},
    )
    return {"ok": True, "data": data}


@router.get("/telemetry", response_model=TelemetryEnvelope, tags=["telemetry"])
def list_telemetry(
    request: Request,
    since: str | None = None,
    until: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    result: str | None = None,
    source: str | None = None,
    limit: int = 100,
    offset: int = 0,
    principal: Principal = Depends(require_principal),
):
    """Query recorded events. Filters: since, until, actor, action, result, source."""
    try:
        since_value = parse_bound(since, end=False) if since else None
        until_value = parse_bound(until, end=True) if until else None
    except ValueError as exc:
        raise APIError(422, "invalid", "since and until must be ISO 8601 timestamps") from exc
    if limit < 1 or limit > 500 or offset < 0:
        raise APIError(422, "invalid", "limit must be 1 to 500 and offset must be >= 0")
    rows, total = query_events(
        request.app.state.db,
        since=since_value,
        until=until_value,
        actor=actor or None,
        action=action or None,
        result=result or None,
        source=source or None,
        limit=limit,
        offset=offset,
    )
    track(
        request,
        principal,
        "telemetry.query",
        "telemetry",
        "success",
        {"count": len(rows), "action_filter": action or "", "actor_filter": actor or ""},
    )
    return {
        "ok": True,
        "data": rows,
        "meta": {"count": len(rows), "total": total, "limit": limit, "offset": offset},
    }
