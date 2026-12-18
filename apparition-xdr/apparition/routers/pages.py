from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from apparition import domain
from apparition.auth import COOKIE, Principal, actor_name, require_page_user, resolve_principal, safe_next
from apparition.clock import parse_bound
from apparition.permissions import DATALAKE_HUNT, ROLES, has_capability
from apparition.seed import ALERT_STATUSES, DEMO_USERS, INCIDENT_STATUSES, SEVERITIES
from apparition.telemetry import distinct_actions, from_request, query_events
from apparition.templating import render
from apparition.contracts import scope_to_msp
from apparition.usage import UsageStore

router = APIRouter(include_in_schema=False)


def _demo_rows() -> list[dict]:
    return [
        {
            "username": person.username,
            "password": person.password,
            "role": person.role,
            "api_key": person.api_key,
            "display_name": person.display_name,
        }
        for person in DEMO_USERS
    ]


def _view(request: Request, principal: Principal, template: str, active: str, **context):
    from_request(
        request,
        actor=principal.username,
        action="page.view",
        target=request.url.path,
        result="success",
        session_id=principal.session_id,
        source="ui",
        auth_method=principal.auth_method,
    )
    return render(request, template, user=principal.as_public(), active=active, **context)


@router.get("/login")
def login_page(request: Request, next: str = "/"):
    principal = resolve_principal(request)
    if principal is not None:
        return RedirectResponse(safe_next(next), status_code=303)
    from_request(
        request,
        actor="anonymous",
        action="page.view",
        target="/login",
        result="success",
        source="ui",
    )
    return render(
        request,
        "login.html",
        demo_users=_demo_rows(),
        error="",
        next_path=safe_next(next),
        username="",
    )


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
):
    db = request.app.state.db
    settings = request.app.state.settings
    user = domain.authenticate(db, username, password)
    actor = actor_name(username)
    if user is None:
        from_request(
            request,
            actor=actor,
            action="auth.login",
            target=f"user:{actor}",
            result="failure",
            source="ui",
            details={"reason": "invalid_credentials"},
        )
        return render(
            request,
            "login.html",
            status_code=401,
            demo_users=_demo_rows(),
            error="Those credentials are not in this simulation.",
            next_path=safe_next(next),
            username=username if actor != "unknown" else "",
        )
    session = domain.create_session(db, user["id"], settings.session_hours)
    domain.touch_last_login(db, user["id"])
    from_request(
        request,
        actor=user["username"],
        action="auth.login",
        target=f"user:{user['username']}",
        result="success",
        session_id=session["public_id"],
        source="ui",
        auth_method="cookie",
    )
    response = RedirectResponse(safe_next(next), status_code=303)
    response.set_cookie(
        COOKIE,
        session["token"],
        httponly=True,
        samesite="lax",
        max_age=settings.session_hours * 3600,
        path="/",
    )
    return response


@router.post("/logout")
def logout(request: Request, principal: Principal = Depends(require_page_user)):
    token = request.cookies.get(COOKIE, "")
    revoked = domain.revoke_session(request.app.state.db, token) if token else False
    from_request(
        request,
        actor=principal.username,
        action="auth.logout",
        target=f"user:{principal.username}",
        result="success",
        session_id=principal.session_id,
        source="ui",
        auth_method=principal.auth_method,
        details={"revoked": revoked},
    )
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/")
def dashboard(request: Request, principal: Principal = Depends(require_page_user)):
    db = request.app.state.db
    board = domain.dashboard(db)
    events, _total = query_events(db, limit=6)
    return _view(request, principal, "dashboard.html", "dashboard", board=board, events=events)


@router.get("/alerts")
def alerts(
    request: Request,
    principal: Principal = Depends(require_page_user),
    status: str = "",
    severity: str = "",
    q: str = "",
):
    rows = domain.list_alerts(
        request.app.state.db,
        status or None,
        severity or None,
        q or None,
    )
    return _view(
        request,
        principal,
        "alerts.html",
        "alerts",
        alerts=rows,
        status=status,
        severity=severity,
        q=q,
        statuses=ALERT_STATUSES,
        severities=SEVERITIES,
    )


@router.get("/alerts/{alert_id}")
def alert_detail(alert_id: int, request: Request, principal: Principal = Depends(require_page_user)):
    alert = domain.get_alert(request.app.state.db, alert_id)
    directory = domain.list_directory(request.app.state.db)
    return _view(
        request,
        principal,
        "alert_detail.html",
        "alerts",
        alert=alert,
        directory=directory,
    )


@router.get("/hosts")
def hosts(request: Request, principal: Principal = Depends(require_page_user)):
    rows = domain.list_hosts(request.app.state.db)
    return _view(request, principal, "hosts.html", "hosts", hosts=rows)


@router.get("/hosts/{host_id}")
def host_detail(host_id: int, request: Request, principal: Principal = Depends(require_page_user)):
    host = domain.get_host(request.app.state.db, host_id)
    related = [
        alert
        for alert in domain.list_alerts(request.app.state.db, None, None, None)
        if alert["host_id"] == host_id
    ]
    return _view(request, principal, "host_detail.html", "hosts", host=host, related=related)


@router.get("/incidents")
def incidents(request: Request, principal: Principal = Depends(require_page_user)):
    rows = domain.list_incidents(request.app.state.db)
    return _view(
        request,
        principal,
        "incidents.html",
        "incidents",
        incidents=rows,
        severities=SEVERITIES,
    )


@router.get("/incidents/{incident_id}")
def incident_detail(incident_id: int, request: Request, principal: Principal = Depends(require_page_user)):
    incident = domain.get_incident(request.app.state.db, incident_id)
    directory = domain.list_directory(request.app.state.db)
    return _view(
        request,
        principal,
        "incident_detail.html",
        "incidents",
        incident=incident,
        directory=directory,
        statuses=INCIDENT_STATUSES,
        severities=SEVERITIES,
    )


@router.get("/settings")
def settings_page(request: Request, principal: Principal = Depends(require_page_user)):
    settings = request.app.state.settings
    users = domain.list_users(
        request.app.state.db,
        include_key=has_capability(principal.role, "users.write"),
    )
    webhook_host = ""
    if settings.webhook_url:
        from urllib.parse import urlsplit

        webhook_host = urlsplit(settings.webhook_url).hostname or ""
    runtime = {
        "host": settings.host,
        "port": settings.port,
        "loopback": settings.loopback,
        "telemetry_path": str(settings.telemetry_path),
        "max_bytes": settings.telemetry_max_bytes,
        "backups": settings.telemetry_backups,
        "total_files": settings.telemetry_backups + 1,
        "db_rows": settings.telemetry_db_max_rows,
        "webhook_on": bool(settings.webhook_url),
        "webhook_host": webhook_host,
        "syslog_on": bool(settings.syslog_host),
        "syslog_host": settings.syslog_host,
        "syslog_port": settings.syslog_port,
        "forwarding": settings.forwarding_enabled,
    }
    return _view(
        request,
        principal,
        "settings.html",
        "settings",
        people=users,
        runtime=runtime,
        roles=ROLES,
    )


@router.get("/usage")
def usage_page(
    request: Request,
    principal: Principal = Depends(require_page_user),
    days: int = 30,
    msp_id: str = "",
):
    if days < 7 or days > 180:
        days = 30
    store = UsageStore(request.app.state.settings.data_dir)
    summary = store.summary()
    customers = store.list_customers()
    msps = store.list_msps()
    if principal.msp_id:
        msp_id = principal.msp_id
        msps = [msp for msp in msps if msp["msp_id"] == principal.msp_id]
    coverage = "direct" if msp_id == "direct" else None
    msp_filter = None if msp_id in {"", "direct"} else msp_id
    as_of = summary["end"]
    managers = store.coverage_on(as_of) if as_of else {}
    for customer in customers:
        manager = managers.get(customer["customer_id"])
        customer["partner"] = manager["msp_name"] if manager else "Direct"
        customer["relationship_type"] = manager["relationship_type"] if manager else "direct"
    if msp_filter:
        customers = [customer for customer in customers if managers.get(customer["customer_id"], {}).get("msp_id") == msp_filter]
    elif coverage == "direct":
        customers = [customer for customer in customers if customer["customer_id"] not in managers]
    commercial = _commercial_bundle(store, principal, summary.get("end"))
    _attach_utilization(customers, commercial)
    series = []
    if summary["end"]:
        from datetime import date, timedelta

        end_day = date.fromisoformat(summary["end"])
        start_day = end_day - timedelta(days=days - 1)
        points = store.active_devices("day", start_day.isoformat(), end_day.isoformat(), None, msp_filter, coverage)
        peak = max((point["active_devices"] for point in points), default=0) or 1
        indexed = {point["period"]: point["active_devices"] for point in points}
        cursor = start_day
        while cursor <= end_day:
            key = cursor.isoformat()
            count = indexed.get(key, 0)
            series.append(
                {
                    "label": cursor.strftime("%m-%d"),
                    "count": count,
                    "pct": round(count / peak * 100) if count else 0,
                    "show_label": cursor.day == 1 or cursor == start_day or cursor == end_day or cursor.day % 5 == 0,
                }
            )
            cursor += timedelta(days=1)
    if msp_filter or coverage:
        summary = dict(summary)
        summary["customers"] = len(customers)
        summary["devices"] = sum(customer["device_count"] for customer in customers)
        summary["latest_active_devices"] = series[-1]["count"] if series else 0
    return _view(
        request,
        principal,
        "usage.html",
        "usage",
        summary=summary,
        customers=customers,
        series=series,
        days=days,
        msps=msps,
        msp_id=msp_id,
    )


def _commercial_bundle(store: UsageStore, principal: Principal, as_of: str | None) -> dict:
    from datetime import date

    bundle = store.commercials(as_of or date.today().isoformat())
    if not principal.msp_id:
        return bundle
    allowed = set(store.active_customer_ids(principal.msp_id, bundle["as_of"]))
    return scope_to_msp(bundle, principal.msp_id, allowed)


def _money(amount: str, currency: str) -> str:
    return f"{currency} {float(amount):,.0f}"


def _attach_utilization(customers: list[dict], bundle: dict) -> None:
    util = {item["customer_id"]: item for item in bundle["utilization"]["customers"]}
    for customer in customers:
        match = util.get(customer["customer_id"])
        if not match or match["utilization"] is None:
            customer["utilization_label"] = "—"
            customer["utilization_position"] = ""
            continue
        customer["utilization_label"] = f"{float(match['utilization']) * 100:.0f}%"
        customer["utilization_position"] = match["position"]
        customer["licensed_seats"] = match["licensed_seats"]


def _pct(value) -> str:
    if value in (None, ""):
        return "—"
    return f"{float(value) * 100:.1f}%"


def _usd(value) -> str:
    if value in (None, ""):
        return "—"
    return f"USD {float(value):,.0f}"


@router.get("/datalake")
def datalake_page(request: Request, principal: Principal = Depends(require_page_user), customer_id: str = "", notice: str = ""):
    store = UsageStore(request.app.state.settings.data_dir)
    allowed = None
    if principal.msp_id:
        as_of = store.summary().get("end") or ""
        allowed = set(store.active_customer_ids(principal.msp_id, as_of))
    report = store.lake(customer_id or None)
    entitlements = report["entitlements"]
    if allowed is not None:
        entitlements = [row for row in entitlements if row["customer_id"] in allowed]
        if report["customer_id"] not in allowed:
            report = store.lake(entitlements[0]["customer_id"] if entitlements else None)
            entitlements = [row for row in report["entitlements"] if row["customer_id"] in allowed]
    storage = []
    peak = 1.0
    for row in report.get("storage") or []:
        peak = max(peak, float(row["gb_stored"] or 0))
    for row in report.get("storage") or []:
        storage.append({
            "label": row["usage_date"][5:],
            "pct": round(float(row["gb_stored"]) / peak * 100) if float(row["gb_stored"]) else 0,
            "show": row["usage_date"].endswith("01") or row["usage_date"].endswith("15"),
        })
    latest = (report.get("storage") or [None])[-1]
    sources = []
    if latest:
        latest = dict(latest)
        for key in ("gb_stored", "gb_ingested", "gb_hot", "gb_cold", "allowance_gb", "overage_gb"):
            latest[key] = f"{float(latest[key]):,.1f}"
        for key in ("ingest_cost", "storage_cost", "query_cost"):
            latest[key] = f"{float(latest[key]):,.2f}"
    for source in report.get("sources") or []:
        item = dict(source)
        item["gb_ingested"] = f"{float(item['gb_ingested']):,.1f}"
        item["events"] = f"{int(item['events']):,}"
        sources.append(item)
    return _view(
        request,
        principal,
        "datalake.html",
        "datalake",
        entitlements=entitlements,
        customer_id=report.get("customer_id") or "",
        sources=sources,
        storage=storage,
        latest=latest,
        queries=report.get("queries") or [],
        egress=report.get("egress") or [],
        labels=report.get("labels") or [],
        can_hunt=has_capability(principal.role, DATALAKE_HUNT),
        notice=notice,
        has_data=bool(entitlements),
    )


@router.post("/datalake/search")
def datalake_search_form(
    request: Request,
    principal: Principal = Depends(require_page_user),
    customer_id: str = Form(...),
    query: str = Form(...),
):
    return _lake_form(request, principal, customer_id, "search", query)


@router.post("/datalake/hunt")
def datalake_hunt_form(
    request: Request,
    principal: Principal = Depends(require_page_user),
    customer_id: str = Form(...),
    query: str = Form(...),
):
    if not has_capability(principal.role, DATALAKE_HUNT):
        from_request(
            request, actor=principal.username, action="permission.denied", target=f"customer:{customer_id}",
            result="denied", session_id=principal.session_id, source="ui", auth_method=principal.auth_method,
            details={"customer_id": customer_id, "required_capability": DATALAKE_HUNT},
        )
        return RedirectResponse(f"/datalake?customer_id={customer_id}&notice=hunt-denied", status_code=303)
    return _lake_form(request, principal, customer_id, "hunt", query)


def _lake_form(request: Request, principal: Principal, customer_id: str, query_type: str, query: str):
    text = (query or "").strip()
    if not text or len(text) > 200:
        return RedirectResponse(f"/datalake?customer_id={customer_id}&notice=invalid", status_code=303)
    store = UsageStore(request.app.state.settings.data_dir)
    if principal.msp_id:
        allowed = set(store.active_customer_ids(principal.msp_id, store.summary().get("end") or ""))
        if customer_id not in allowed:
            from_request(
                request, actor=principal.username, action="permission.denied", target=f"customer:{customer_id}",
                result="denied", session_id=principal.session_id, source="ui", auth_method=principal.auth_method,
                details={"customer_id": customer_id, "msp_id": principal.msp_id, "required_capability": "tenant.scope"},
            )
            return RedirectResponse("/datalake?notice=denied", status_code=303)
    row = store.add_lake_query(customer_id, principal.username, query_type, text, "ui")
    if row is None:
        return RedirectResponse("/datalake?notice=missing", status_code=303)
    from_request(
        request, actor=principal.username, action=f"datalake.{query_type}", target=f"customer:{customer_id}",
        result="success", session_id=principal.session_id, source="ui", auth_method=principal.auth_method,
        details={"customer_id": customer_id, "scanned_gb": row["scanned_gb"], "query_id": row["query_id"]},
    )
    return RedirectResponse(f"/datalake?customer_id={customer_id}&notice={query_type}", status_code=303)


@router.get("/economics")
def economics_page(request: Request, principal: Principal = Depends(require_page_user)):
    store = UsageStore(request.app.state.settings.data_dir)
    allowed = None
    if principal.msp_id:
        as_of = store.summary().get("end")
        allowed = set(store.active_customer_ids(principal.msp_id, as_of or ""))
    report = store.economics(allowed)
    months = report["months"]
    peak = 1.0
    for row in months:
        peak = max(peak, float(row["recognized_revenue"]), float(row["total_cogs"]))
    series = []
    for row in months:
        series.append({
            "label": row["month"][2:],
            "revenue_pct": round(float(row["recognized_revenue"]) / peak * 100),
            "cogs_pct": round(float(row["total_cogs"]) / peak * 100),
        })
    for row in report["customers"]:
        row["revenue_label"] = _usd(row["recognized_revenue"])
        row["cogs_label"] = _usd(row["total_cogs"])
        row["margin_label"] = _pct(row["gross_margin_pct"])
        row["cogs_device_label"] = _usd(row["cogs_per_active_device"])
        row["revenue_device_label"] = _usd(row["revenue_per_active_device"])
    for row in report["msps"] + report["channels"] + report["industries"] + report["plans"]:
        row["revenue_label"] = _usd(row["recognized_revenue"])
        row["cogs_label"] = _usd(row["total_cogs"])
        row["margin_label"] = _pct(row["gross_margin_pct"])
    bridge = report["bridge"][-8:]
    for row in bridge:
        row["starting_label"] = _usd(row["starting_arr"])
        row["new_label"] = _usd(row["new_arr"])
        row["expansion_label"] = _usd(row["expansion_arr"])
        row["contraction_label"] = _usd(row["contraction_arr"])
        row["churn_label"] = _usd(row["churned_arr"])
        row["ending_label"] = _usd(row["ending_arr"])
        row["nrr_label"] = _pct(row["nrr"])
        row["grr_label"] = _pct(row["grr"])
        row["logo_label"] = _pct(row["logo_churn"])
    company = report["company"]
    latest = report["latest_bridge"] or {}
    return _view(
        request,
        principal,
        "economics.html",
        "economics",
        has_data=bool(months),
        series=series,
        customers=report["customers"],
        msps=report["msps"],
        channels=report["channels"],
        industries=report["industries"],
        plans=report["plans"],
        bridge=bridge,
        revenue_label=_usd(company.get("recognized_revenue")),
        cogs_label=_usd(company.get("total_cogs")),
        margin_label=_pct(company.get("gross_margin_pct")),
        cogs_device_label=_usd(company.get("cogs_per_active_device")),
        nrr_label=_pct(latest.get("nrr")),
        grr_label=_pct(latest.get("grr")),
        logo_label=_pct(latest.get("logo_churn")),
        ending_logos=latest.get("ending_logos", "—"),
        scoped=bool(principal.msp_id),
    )


@router.get("/contracts")
def contracts_page(request: Request, principal: Principal = Depends(require_page_user)):
    store = UsageStore(request.app.state.settings.data_dir)
    summary = store.summary()
    bundle = _commercial_bundle(store, principal, summary.get("end"))
    names = {row["customer_id"]: row["name"] for row in store.list_customers()}
    names.update({row["msp_id"]: row["name"] for row in store.list_msps()})
    names["apparition"] = "Apparition"
    contracts = sorted(bundle["contracts"], key=lambda row: (row["status"] != "active", row["buyer"], row["start_date"]))
    for row in contracts:
        row["seller_name"] = names.get(row["seller"], row["seller"])
        row["buyer_name"] = names.get(row["buyer"], row["buyer"])
        row["arr_label"] = _money(row["annual_recurring_revenue"], row["currency"])
        row["price_label"] = f"{row['currency']} {row['price_per_seat_per_month']}"
        pct = float(row["discount_pct"])
        shown = f"{pct:.0f}" if pct == round(pct) else f"{pct:.1f}"
        row["discount_label"] = f"{shown}% off list"
        row["billing_label"] = {
            "monthly": "billed monthly",
            "quarterly": "billed quarterly",
            "annual_upfront": "annual upfront",
        }.get(row["billing_frequency"], row["billing_frequency"])
    late = [row for row in bundle["invoices"] if row["status"] == "late"]
    late.sort(key=lambda row: row["due_date"])
    for row in late:
        row["amount_label"] = _money(row["amount"], row["currency"])
    pools = bundle["utilization"]["msps"]
    for row in pools:
        row["utilization_label"] = "—" if row["utilization"] is None else f"{float(row['utilization']) * 100:.0f}%"
    overall = bundle["utilization"]["overall"]
    overall_label = "—" if overall["utilization"] is None else f"{float(overall['utilization']) * 100:.0f}%"
    return _view(
        request,
        principal,
        "contracts.html",
        "contracts",
        contracts=contracts,
        late_invoices=late[:12],
        pools=pools,
        apparition_arr=_money(bundle["arr"]["apparition_arr_usd"], "USD"),
        resale_arr=_money(bundle["arr"]["resale_arr_usd"], "USD"),
        overall_label=overall_label,
        over_deployed=len(bundle["utilization"]["over_deployed"]),
        invoice_counts=bundle["invoices_summary"],
        has_data=bool(bundle["contracts"]),
    )


@router.get("/msps")
def msps_page(request: Request, principal: Principal = Depends(require_page_user)):
    store = UsageStore(request.app.state.settings.data_dir)
    msps = store.list_msps()
    if principal.msp_id:
        msps = [msp for msp in msps if msp["msp_id"] == principal.msp_id]
    relationships = []
    for msp in msps:
        relationships.extend(store.relationships_for(msp_id=msp["msp_id"]))
    return _view(
        request,
        principal,
        "msps.html",
        "msps",
        msps=msps,
        relationships=relationships,
    )


@router.get("/users")
def users_page(request: Request, principal: Principal = Depends(require_page_user)):
    people = domain.people_overview(request.app.state.db)
    histories = {person["username"]: domain.login_history(request.app.state.db, person["username"], limit=6) for person in people}
    return _view(request, principal, "users.html", "users", people=people, histories=histories)


@router.get("/telemetry")
def telemetry_page(
    request: Request,
    principal: Principal = Depends(require_page_user),
    since: str = "",
    until: str = "",
    actor: str = "",
    action: str = "",
    result: str = "",
    source: str = "",
    offset: int = 0,
):
    error = ""
    since_value = None
    until_value = None
    try:
        if since:
            since_value = parse_bound(since, end=False)
        if until:
            until_value = parse_bound(until, end=True)
    except ValueError:
        error = "Time filters must be ISO 8601, for example 2026-11-24 or 2026-11-24T18:00:00Z."
    limit = 50
    if offset < 0:
        offset = 0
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
    return _view(
        request,
        principal,
        "telemetry.html",
        "telemetry",
        events=rows,
        total=total,
        actions=distinct_actions(request.app.state.db),
        filters={
            "since": since,
            "until": until,
            "actor": actor,
            "action": action,
            "result": result,
            "source": source,
            "offset": offset,
        },
        limit=limit,
        error=error,
    )


@router.get("/docs")
def docs_page(request: Request):
    return render(request, "docs.html")
