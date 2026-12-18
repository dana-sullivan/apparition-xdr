from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from apparition.auth import Principal, require_principal
from apparition.permissions import DATALAKE_HUNT, has_capability
from apparition.errors import APIError
from apparition.telemetry import from_request, infer_source
from apparition.contracts import scope_to_msp
from apparition.usage import DEFINITION, UsageStore, utc_today

router = APIRouter(prefix="/api/v1", tags=["usage"])


class ActivePoint(BaseModel):
    period: str
    active_devices: int


class ActiveSeries(BaseModel):
    definition: str
    metric: str
    start: str
    end: str
    customer_id: str | None = None
    msp_id: str | None = None
    coverage: str | None = None
    series: list[ActivePoint]


class ActiveEnvelope(BaseModel):
    ok: bool
    data: ActiveSeries


class CustomerModel(BaseModel):
    customer_id: str
    name: str
    industry: str
    plan: str
    region: str
    country: str | None = None
    city: str | None = None
    employee_count: int | None = None
    description: str | None = None
    device_count: int
    signup_date: str
    status: str
    churned_date: str | None = None
    latest_active_devices: int | None = None
    latest_date: str | None = None
    licensed_seats: int | None = None
    utilization: str | None = None
    entitlement_arr: str | None = None
    entitlement_currency: str | None = None


class CustomerListEnvelope(BaseModel):
    ok: bool
    data: list[CustomerModel]
    meta: dict


class CustomerEnvelope(BaseModel):
    ok: bool
    data: CustomerModel


class DeviceModel(BaseModel):
    device_id: str
    customer_id: str
    hostname: str
    os: str
    form_factor: str
    sensor_version: str
    status: str
    enrolled_at: str
    decommissioned_at: str | None = None
    first_seen: str
    last_seen: str | None = None


class DeviceListEnvelope(BaseModel):
    ok: bool
    data: list[DeviceModel]
    meta: dict


class UsageSummary(BaseModel):
    customers: int
    devices: int
    start: str | None = None
    end: str | None = None
    latest_active_devices: int
    definition: str


class UsageSummaryEnvelope(BaseModel):
    ok: bool
    data: UsageSummary


def _store(request: Request) -> UsageStore:
    return UsageStore(request.app.state.settings.data_dir)


def _audit(request: Request, principal: Principal, action: str, target: str, result: str = "success", details: dict | None = None) -> None:
    merged = dict(details or {})
    if principal.msp_id:
        merged.setdefault("msp_id", principal.msp_id)
    from_request(
        request,
        actor=principal.username,
        action=action,
        target=target,
        result=result,
        session_id=principal.session_id,
        source=infer_source(request, principal),
        auth_method=principal.auth_method,
        details=merged,
    )


def _deny_tenant(request: Request, principal: Principal, customer_id: str) -> None:
    _audit(
        request,
        principal,
        "permission.denied",
        f"customer:{customer_id}",
        "denied",
        {"customer_id": customer_id, "required_capability": "tenant.scope"},
    )
    raise APIError(403, "forbidden", "That tenant is outside your MSP book")


def _bundle(store: UsageStore, principal: Principal) -> dict:
    as_of = store.summary().get("end") or utc_today().isoformat()
    bundle = store.commercials(as_of)
    if not principal.msp_id:
        return bundle
    allowed = set(store.active_customer_ids(principal.msp_id, as_of))
    return scope_to_msp(bundle, principal.msp_id, allowed)


def _visible_customers(store: UsageStore, principal: Principal, on_date: str) -> set[str] | None:
    if not principal.msp_id:
        return None
    return set(store.active_customer_ids(principal.msp_id, on_date))


def _dates(start: str | None, end: str | None, default_days: int = 30) -> tuple[str, str]:
    try:
        end_day = date.fromisoformat(end) if end else utc_today()
        start_day = date.fromisoformat(start) if start else end_day - timedelta(days=default_days - 1)
    except ValueError as exc:
        raise APIError(422, "invalid", "start and end must be YYYY-MM-DD") from exc
    if start_day > end_day:
        raise APIError(422, "invalid", "start must be on or before end")
    if (end_day - start_day).days > 3660:
        raise APIError(422, "invalid", "date range is too large")
    return start_day.isoformat(), end_day.isoformat()


def _series(request, principal, grain: str, metric: str, start: str | None, end: str | None, customer_id: str | None, msp_id: str | None, coverage: str | None):
    store = _store(request)
    start_day, end_day = _dates(start, end)
    if principal.msp_id:
        if msp_id and msp_id != principal.msp_id:
            _deny_tenant(request, principal, msp_id)
        if coverage == "direct":
            _deny_tenant(request, principal, "direct")
        msp_id = principal.msp_id
        coverage = None
    if customer_id:
        if store.get_customer(customer_id) is None:
            raise APIError(404, "not_found", "Customer not found")
        allowed = _visible_customers(store, principal, end_day)
        if allowed is not None and customer_id not in allowed:
            _deny_tenant(request, principal, customer_id)
    if msp_id and store.get_msp(msp_id) is None:
        raise APIError(404, "not_found", "MSP not found")
    if coverage not in {None, "", "direct", "msp"}:
        raise APIError(422, "invalid", "coverage must be direct or msp")
    points = store.active_devices(grain, start_day, end_day, customer_id, msp_id or None, coverage or None)
    _audit(
        request,
        principal,
        f"usage.{grain}",
        f"customer:{customer_id}" if customer_id else (f"msp:{msp_id}" if msp_id else "all"),
        details={"customer_id": customer_id, "msp_id": msp_id, "coverage": coverage},
    )
    return {
        "ok": True,
        "data": {
            "definition": DEFINITION,
            "metric": metric,
            "start": start_day,
            "end": end_day,
            "customer_id": customer_id,
            "msp_id": msp_id,
            "coverage": coverage or None,
            "series": points,
        },
    }


@router.get("/usage/summary", response_model=UsageSummaryEnvelope)
def usage_summary(request: Request, principal: Principal = Depends(require_principal)):
    """Simulated fleet size and the latest daily active device count."""
    data = _store(request).summary()
    _audit(request, principal, "usage.summary", "usage")
    return {"ok": True, "data": data}


@router.get("/usage/daily", response_model=ActiveEnvelope)
def usage_daily(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    customer_id: str | None = None,
    msp_id: str | None = None,
    coverage: str | None = None,
    principal: Principal = Depends(require_principal),
):
    """Daily active devices. Filter by customer, MSP, or direct versus MSP-managed."""
    return _series(request, principal, "day", "daily_active_devices", start, end, customer_id, msp_id, coverage)


@router.get("/usage/weekly", response_model=ActiveEnvelope)
def usage_weekly(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    customer_id: str | None = None,
    msp_id: str | None = None,
    coverage: str | None = None,
    principal: Principal = Depends(require_principal),
):
    """Weekly active devices. A device counts once per week if it uploaded on any day that week."""
    return _series(request, principal, "week", "weekly_active_devices", start, end, customer_id, msp_id, coverage)


@router.get("/usage/monthly", response_model=ActiveEnvelope)
def usage_monthly(
    request: Request,
    start: str | None = None,
    end: str | None = None,
    customer_id: str | None = None,
    msp_id: str | None = None,
    coverage: str | None = None,
    principal: Principal = Depends(require_principal),
):
    """Monthly active devices. A device counts once per month if it uploaded on any day that month."""
    return _series(request, principal, "month", "monthly_active_devices", start, end, customer_id, msp_id, coverage)


class ContractModel(BaseModel):
    contract_id: str
    contract_type: str
    seller: str
    buyer: str
    start_date: str
    end_date: str | None = None
    term_months: int
    auto_renew: int
    status: str
    licensed_seats: int
    price_per_seat_per_month: str
    list_price: str
    discount_pct: str
    billing_frequency: str
    payment_terms: str
    currency: str
    total_contract_value: str
    annual_recurring_revenue: str
    overage_policy: str
    plan: str
    description: str


class ContractListEnvelope(BaseModel):
    ok: bool
    data: list[ContractModel]
    meta: dict


class ContractEnvelope(BaseModel):
    ok: bool
    data: ContractModel


class InvoiceModel(BaseModel):
    invoice_id: str
    contract_id: str
    invoice_date: str
    due_date: str
    amount: str
    currency: str
    paid_date: str | None = None
    status: str


class InvoiceListEnvelope(BaseModel):
    ok: bool
    data: list[InvoiceModel]
    meta: dict


class CommercialSummaryEnvelope(BaseModel):
    ok: bool
    data: dict


class UtilizationEnvelope(BaseModel):
    ok: bool
    data: dict


class MspModel(BaseModel):
    msp_id: str
    name: str
    msp_type: str
    region: str
    country: str | None = None
    city: str | None = None
    employee_count: int | None = None
    services: str
    partner_tier: str
    signup_date: str
    description: str | None = None


class MspEnvelope(BaseModel):
    ok: bool
    data: MspModel


class MspListEnvelope(BaseModel):
    ok: bool
    data: list[MspModel]
    meta: dict


class RelationshipModel(BaseModel):
    relationship_id: int
    customer_id: str
    customer_name: str
    msp_id: str
    msp_name: str
    relationship_type: str
    start_date: str
    end_date: str | None = None
    billing: str


class RelationshipListEnvelope(BaseModel):
    ok: bool
    data: list[RelationshipModel]
    meta: dict


@router.get("/msps", response_model=MspListEnvelope)
def list_msps(request: Request, principal: Principal = Depends(require_principal)):
    """Simulated MSPs, MSSPs, MDR providers, and resellers."""
    rows = _store(request).list_msps()
    if principal.msp_id:
        rows = [row for row in rows if row["msp_id"] == principal.msp_id]
    _audit(request, principal, "msp.list", "msp:*")
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/msps/{msp_id}", response_model=MspEnvelope)
def get_msp(msp_id: str, request: Request, principal: Principal = Depends(require_principal)):
    """One simulated service provider."""
    if principal.msp_id and principal.msp_id != msp_id:
        _deny_tenant(request, principal, msp_id)
    row = _store(request).get_msp(msp_id)
    if row is None:
        raise APIError(404, "not_found", "MSP not found")
    _audit(request, principal, "msp.get", f"msp:{msp_id}", details={"msp_id": msp_id})
    return {"ok": True, "data": row}


@router.get("/msps/{msp_id}/customers", response_model=RelationshipListEnvelope)
def msp_customers(msp_id: str, request: Request, principal: Principal = Depends(require_principal)):
    """Customer relationships for one MSP, including ended ones."""
    if principal.msp_id and principal.msp_id != msp_id:
        _deny_tenant(request, principal, msp_id)
    if _store(request).get_msp(msp_id) is None:
        raise APIError(404, "not_found", "MSP not found")
    rows = _store(request).relationships_for(msp_id=msp_id)
    _audit(request, principal, "msp.customers", f"msp:{msp_id}", details={"msp_id": msp_id})
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


def _contract_or_deny(bundle: dict, contract_id: str, request: Request, principal: Principal) -> dict:
    for row in bundle["contracts"]:
        if row["contract_id"] == contract_id:
            return row
    store = _store(request)
    full = store.commercials(bundle["as_of"])
    if any(row["contract_id"] == contract_id for row in full["contracts"]):
        _deny_tenant(request, principal, contract_id)
    raise APIError(404, "not_found", "Contract not found")


class EconomicsEnvelope(BaseModel):
    ok: bool
    data: dict


class LakeQueryBody(BaseModel):
    query: str


def _lake_customer_or_deny(store, principal, customer_id: str, request: Request):
    if store.get_customer(customer_id) is None:
        raise APIError(404, "not_found", "Customer not found")
    allowed = _visible_customers(store, principal, utc_today().isoformat())
    if allowed is not None and customer_id not in allowed:
        _deny_tenant(request, principal, customer_id)


@router.get("/datalake", response_model=EconomicsEnvelope)
def datalake_index(request: Request, customer_id: str | None = None, principal: Principal = Depends(require_principal)):
    """Sources, retention, storage, and recent queries for one tenant's data lake."""
    store = _store(request)
    if customer_id:
        _lake_customer_or_deny(store, principal, customer_id, request)
    report = store.lake(customer_id)
    if principal.msp_id:
        allowed = _visible_customers(store, principal, utc_today().isoformat()) or set()
        report["entitlements"] = [row for row in report["entitlements"] if row["customer_id"] in allowed]
        if report["customer_id"] not in allowed:
            report["customer_id"] = report["entitlements"][0]["customer_id"] if report["entitlements"] else None
            report = store.lake(report["customer_id"]) if report["customer_id"] else report
            report["entitlements"] = [row for row in report["entitlements"] if row["customer_id"] in allowed]
    _audit(request, principal, "datalake.view", f"customer:{report.get('customer_id') or '*'}")
    return {"ok": True, "data": report}


@router.post("/datalake/{customer_id}/search", response_model=EconomicsEnvelope)
def datalake_search(customer_id: str, payload: LakeQueryBody, request: Request, principal: Principal = Depends(require_principal)):
    """Simulated data-lake search. The text is recorded and not executed."""
    return _run_lake_query(request, principal, customer_id, "search", payload.query)


@router.post("/datalake/{customer_id}/hunt", response_model=EconomicsEnvelope)
def datalake_hunt(customer_id: str, payload: LakeQueryBody, request: Request, principal: Principal = Depends(require_principal)):
    """Simulated threat-hunt query across the tenant's retained lake."""
    if not has_capability(principal.role, DATALAKE_HUNT):
        _audit(
            request, principal, "permission.denied", f"customer:{customer_id}", "denied",
            {"customer_id": customer_id, "required_capability": DATALAKE_HUNT},
        )
        raise APIError(403, "forbidden", "Not permitted to run a threat hunt")
    return _run_lake_query(request, principal, customer_id, "hunt", payload.query)


def _run_lake_query(request, principal, customer_id: str, query_type: str, query_text: str):
    text = (query_text or "").strip()
    if not text or len(text) > 200:
        raise APIError(422, "invalid", "Query text must be 1 to 200 characters")
    store = _store(request)
    _lake_customer_or_deny(store, principal, customer_id, request)
    row = store.add_lake_query(customer_id, principal.username, query_type, text, "api" if principal.auth_method == "api_key" else "ui")
    if row is None:
        raise APIError(404, "not_found", "Customer not found")
    _audit(
        request, principal, f"datalake.{query_type}", f"customer:{customer_id}",
        details={"customer_id": customer_id, "scanned_gb": row["scanned_gb"], "query_id": row["query_id"]},
    )
    return {"ok": True, "data": row}


@router.get("/economics", response_model=EconomicsEnvelope)
def economics(request: Request, principal: Principal = Depends(require_principal)):
    """Gross margin, unit cost, ARR bridge, and cohort NRR for the simulated book."""
    store = _store(request)
    allowed = _visible_customers(store, principal, utc_today().isoformat())
    _audit(request, principal, "economics.summary", "economics")
    return {"ok": True, "data": store.economics(allowed)}


@router.get("/contracts/summary", response_model=CommercialSummaryEnvelope)
def contract_summary(request: Request, principal: Principal = Depends(require_principal)):
    """ARR in USD, invoice status, and overall license utilization."""
    bundle = _bundle(_store(request), principal)
    _audit(request, principal, "contract.summary", "contract:*")
    return {
        "ok": True,
        "data": {
            "as_of": bundle["as_of"],
            "arr": bundle["arr"],
            "utilization": bundle["utilization"]["overall"],
            "invoices": bundle["invoices_summary"],
            "over_deployed": bundle["utilization"]["over_deployed"],
        },
    }


@router.get("/contracts", response_model=ContractListEnvelope)
def list_contracts(
    request: Request,
    contract_type: str | None = None,
    status: str | None = None,
    principal: Principal = Depends(require_principal),
):
    """Direct, MSP wholesale, and MSP-to-customer contracts."""
    rows = _bundle(_store(request), principal)["contracts"]
    if contract_type:
        rows = [row for row in rows if row["contract_type"] == contract_type]
    if status:
        rows = [row for row in rows if row["status"] == status]
    rows = sorted(rows, key=lambda row: (row["status"] != "active", row["contract_id"]))
    _audit(request, principal, "contract.list", "contract:*")
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/utilization", response_model=UtilizationEnvelope)
def utilization(request: Request, principal: Principal = Depends(require_principal)):
    """License utilization for customers, MSP pools, and the whole book."""
    bundle = _bundle(_store(request), principal)
    _audit(request, principal, "contract.utilization", "contract:*")
    data = dict(bundle["utilization"])
    data["as_of"] = bundle["as_of"]
    data["window_start"] = bundle["window_start"]
    return {"ok": True, "data": data}


@router.get("/contracts/{contract_id}", response_model=ContractEnvelope)
def get_contract(contract_id: str, request: Request, principal: Principal = Depends(require_principal)):
    """One simulated contract."""
    bundle = _bundle(_store(request), principal)
    row = _contract_or_deny(bundle, contract_id, request, principal)
    _audit(request, principal, "contract.get", f"contract:{contract_id}")
    return {"ok": True, "data": row}


@router.get("/contracts/{contract_id}/invoices", response_model=InvoiceListEnvelope)
def contract_invoices(contract_id: str, request: Request, principal: Principal = Depends(require_principal)):
    """Invoices and whether each one was paid, late, or still open."""
    bundle = _bundle(_store(request), principal)
    _contract_or_deny(bundle, contract_id, request, principal)
    rows = [row for row in bundle["invoices"] if row["contract_id"] == contract_id]
    rows.sort(key=lambda row: row["invoice_date"])
    _audit(request, principal, "contract.invoices", f"contract:{contract_id}")
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


def _attach_entitlement(rows: list[dict], bundle: dict) -> None:
    util = {item["customer_id"]: item for item in bundle["utilization"]["customers"]}
    money = {item["customer_id"]: item for item in bundle["arr"]["by_customer"]}
    for row in rows:
        match = util.get(row["customer_id"])
        booked = money.get(row["customer_id"])
        row["licensed_seats"] = match["licensed_seats"] if match else None
        row["utilization"] = match["utilization"] if match else None
        row["entitlement_arr"] = booked["arr"] if booked else None
        row["entitlement_currency"] = booked["currency"] if booked else None


@router.get("/customers", response_model=CustomerListEnvelope)
def list_customers(request: Request, principal: Principal = Depends(require_principal)):
    """Simulated customer tenants, latest active devices, and license utilization."""
    store = _store(request)
    rows = store.list_customers()
    allowed = _visible_customers(store, principal, utc_today().isoformat())
    if allowed is not None:
        rows = [row for row in rows if row["customer_id"] in allowed]
    _attach_entitlement(rows, _bundle(store, principal))
    _audit(request, principal, "customer.list", "customer:*")
    return {"ok": True, "data": rows, "meta": {"count": len(rows)}}


@router.get("/customers/{customer_id}", response_model=CustomerEnvelope)
def get_customer(customer_id: str, request: Request, principal: Principal = Depends(require_principal)):
    """One simulated customer."""
    store = _store(request)
    row = store.get_customer(customer_id)
    if row is None:
        raise APIError(404, "not_found", "Customer not found")
    allowed = _visible_customers(store, principal, utc_today().isoformat())
    if allowed is not None and customer_id not in allowed:
        _deny_tenant(request, principal, customer_id)
    _attach_entitlement([row], _bundle(store, principal))
    _audit(request, principal, "customer.get", f"customer:{customer_id}", details={"customer_id": customer_id})
    return {"ok": True, "data": row}


@router.get("/customers/{customer_id}/devices", response_model=DeviceListEnvelope)
def list_devices(
    customer_id: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(require_principal),
):
    """Devices enrolled to one simulated customer."""
    store = _store(request)
    if store.get_customer(customer_id) is None:
        raise APIError(404, "not_found", "Customer not found")
    allowed = _visible_customers(store, principal, utc_today().isoformat())
    if allowed is not None and customer_id not in allowed:
        _deny_tenant(request, principal, customer_id)
    rows, total = store.list_devices(customer_id, limit, offset)
    _audit(request, principal, "device.list", f"customer:{customer_id}", details={"customer_id": customer_id})
    return {"ok": True, "data": rows, "meta": {"count": len(rows), "total": total, "limit": limit, "offset": offset}}
