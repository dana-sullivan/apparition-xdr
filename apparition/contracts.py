"""Simulated XDR contracts. Prices are fiction and nothing here sends an invoice."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
BASIS = Decimal("0.0001")
APPARITION = "apparition"

# USD list price per endpoint per month. Typical XDR bands, not a vendor's rate card.
LIST_USD = {
    "starter": Decimal("9.00"),
    "business": Decimal("14.00"),
    "enterprise": Decimal("18.00"),
    "mssp": Decimal("12.00"),
}

# USD received for one unit of the contract currency. Fixed so the mock stays offline.
USD_PER_CURRENCY = {
    "USD": Decimal("1"),
    "GBP": Decimal("1.27"),
    "EUR": Decimal("1.09"),
    "CAD": Decimal("0.74"),
    "SGD": Decimal("0.75"),
}

PARTNER_DISCOUNT = {"registered": 20, "select": 30, "premier": 40}
TERM_DAYS = {"net_30": 30, "net_45": 45, "net_60": 60}
PERIOD_MONTHS = {"monthly": 1, "quarterly": 3, "annual_upfront": 12}

SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
    contract_id TEXT PRIMARY KEY,
    contract_type TEXT NOT NULL,
    seller TEXT NOT NULL,
    buyer TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT,
    term_months INTEGER NOT NULL,
    auto_renew INTEGER NOT NULL,
    status TEXT NOT NULL,
    licensed_seats INTEGER NOT NULL,
    price_per_seat_per_month TEXT NOT NULL,
    list_price TEXT NOT NULL,
    discount_pct TEXT NOT NULL,
    billing_frequency TEXT NOT NULL,
    payment_terms TEXT NOT NULL,
    currency TEXT NOT NULL,
    total_contract_value TEXT NOT NULL,
    annual_recurring_revenue TEXT NOT NULL,
    overage_policy TEXT NOT NULL,
    plan TEXT NOT NULL,
    description TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contracts_buyer ON contracts(buyer, status);
CREATE INDEX IF NOT EXISTS idx_contracts_seller ON contracts(seller, status);
CREATE INDEX IF NOT EXISTS idx_contracts_type ON contracts(contract_type, status);
CREATE TABLE IF NOT EXISTS contract_seat_changes (
    change_id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    seats_before INTEGER NOT NULL,
    seats_after INTEGER NOT NULL,
    reason TEXT NOT NULL,
    FOREIGN KEY (contract_id) REFERENCES contracts(contract_id)
);
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY,
    contract_id TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    amount TEXT NOT NULL,
    currency TEXT NOT NULL,
    paid_date TEXT,
    status TEXT NOT NULL,
    FOREIGN KEY (contract_id) REFERENCES contracts(contract_id)
);
CREATE INDEX IF NOT EXISTS idx_invoices_status ON invoices(status, due_date);
CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    invoice_id TEXT NOT NULL,
    payment_date TEXT NOT NULL,
    amount TEXT NOT NULL,
    currency TEXT NOT NULL,
    FOREIGN KEY (invoice_id) REFERENCES invoices(invoice_id)
);
"""


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def utilization(active_devices: int, licensed_seats: int) -> Decimal | None:
    """License utilization. Above 1 means more active devices than seats."""
    if licensed_seats <= 0:
        return None
    return (Decimal(active_devices) / Decimal(licensed_seats)).quantize(BASIS, rounding=ROUND_HALF_UP)


def volume_discount(seats: int) -> int:
    if seats >= 3000:
        return 30
    if seats >= 2000:
        return 24
    if seats >= 1000:
        return 18
    if seats >= 500:
        return 12
    if seats >= 200:
        return 8
    return 0


def discounted(list_price: Decimal, discount_pct) -> Decimal:
    return money(Decimal(list_price) * (Decimal(100) - Decimal(discount_pct)) / Decimal(100))


def marked_up(wholesale: Decimal, markup_pct) -> Decimal:
    return money(Decimal(wholesale) * (Decimal(100) + Decimal(markup_pct)) / Decimal(100))


def in_currency(usd_amount: Decimal, currency: str) -> Decimal:
    return money(Decimal(usd_amount) / USD_PER_CURRENCY[currency])


def to_usd(amount, currency: str) -> Decimal:
    return money(Decimal(amount) * USD_PER_CURRENCY[currency])


def annual_recurring(price_per_seat, seats: int) -> Decimal:
    return money(Decimal(price_per_seat) * seats * 12)


def contract_value(price_per_seat, seats: int, term_months: int) -> Decimal:
    return money(Decimal(price_per_seat) * seats * term_months)


def add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def _text(value: Decimal) -> str:
    return f"{money(value):.2f}"


def _pct(value) -> str:
    return f"{money(value):.2f}"


@dataclass
class _Deal:
    contract_id: str
    contract_type: str
    seller: str
    buyer: str
    start: date
    end: date | None
    term_months: int
    auto_renew: int
    status: str
    seats: int
    price: Decimal
    list_price: Decimal
    discount_pct: Decimal
    billing_frequency: str
    payment_terms: str
    currency: str
    overage_policy: str
    plan: str
    description: str
    changes: list


def _deal(contract_id, contract_type, seller, buyer, start, term_months, status, seats, plan, discount_pct, currency, billing, terms, overage, auto_renew, description, end=None, price=None, list_price=None) -> _Deal:
    list_usd = LIST_USD[plan]
    local_list = list_price if list_price is not None else in_currency(list_usd, currency)
    local_price = price if price is not None else in_currency(discounted(list_usd, discount_pct), currency)
    finish = end if end is not None else add_months(start, term_months)
    return _Deal(
        contract_id, contract_type, seller, buyer, start, finish, term_months, auto_renew, status,
        seats, local_price, local_list, Decimal(discount_pct), billing, terms, currency, overage,
        plan, description, [],
    )


def _resale(contract_id, seller, buyer, start, term_months, status, seats, plan, partner_discount, markup_pct, currency, billing, terms, overage, description, end=None) -> _Deal:
    wholesale = discounted(LIST_USD[plan], partner_discount)
    customer_usd = marked_up(wholesale, markup_pct)
    discount = money((LIST_USD[plan] - customer_usd) / LIST_USD[plan] * 100)
    return _deal(
        contract_id, "msp_customer", seller, buyer, start, term_months, status, seats, plan, discount,
        currency, billing, terms, overage, 1 if status == "active" else 0, description, end=end,
        price=in_currency(customer_usd, currency),
        list_price=in_currency(LIST_USD[plan], currency),
    )


def _amend(deal: _Deal, effective: date, seats_after: int, reason: str) -> None:
    deal.changes.append((effective, deal.seats, seats_after, reason))
    deal.seats = seats_after


def _signup(customers: dict, customer_id: str, end: date, plus: int = 0) -> date:
    return end - timedelta(days=customers[customer_id].signup_days_ago) + timedelta(days=plus)


def _churn(customers: dict, customer_id: str, end: date) -> date:
    return end - timedelta(days=customers[customer_id].churn_days_ago)


def build_commercials(customers, end: date) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Direct paper, MSP wholesale pools, and MSP-to-customer resale, plus amendments and invoices."""
    by = {item.customer_id: item for item in customers}
    deals: list[_Deal] = []

    def has(customer_id: str) -> bool:
        return customer_id in by

    if has("pemberwick"):
        start = _signup(by, "pemberwick", end)
        renewed = _resale(
            "ctr-pemberwick-1", "hearthstone", "pemberwick", start, 12, "renewed", 1750, "business",
            PARTNER_DISCOUNT["select"], 35, "USD", "annual_upfront", "net_30", "true_up",
            "First year on Hearthstone paper. The bank bought a seat for every teller station and then some.",
            end=add_months(start, 12),
        )
        current = _resale(
            "ctr-pemberwick-2", "hearthstone", "pemberwick", add_months(start, 12), 12, "active", 1750, "business",
            PARTNER_DISCOUNT["select"], 35, "USD", "annual_upfront", "net_30", "true_up",
            "Renewed for a second year. Weekday check-ins already run past the seat count.",
        )
        deals.extend([renewed, current])

    if has("northwharf"):
        deals.append(_resale(
            "ctr-northwharf", "hearthstone", "northwharf", _signup(by, "northwharf", end), 12, "active", 360,
            "starter", PARTNER_DISCOUNT["select"], 35, "USD", "monthly", "net_30", "true_up",
            "A starter bundle for a credit union that is still rolling laptops out to the branches.",
        ))

    if has("kestrel-holm"):
        start = _signup(by, "kestrel-holm", end)
        switched = start + timedelta(days=120)
        deals.append(_resale(
            "ctr-kestrel-copperline", "copperline", "kestrel-holm", start, 12, "expired", 700, "business",
            PARTNER_DISCOUNT["registered"], 15, "USD", "annual_upfront", "net_30", "true_up",
            "Copperline sold the subscription only. The firm left when it wanted someone to watch the alerts.",
            end=switched,
        ))
        deals.append(_resale(
            "ctr-kestrel-hearthstone", "hearthstone", "kestrel-holm", switched, 24, "active", 1000, "business",
            PARTNER_DISCOUNT["select"], 35, "USD", "annual_upfront", "net_30", "true_up",
            "Hearthstone took the estate and sold seats for lawyers the firm has not hired yet.",
        ))

    if has("pinon-health"):
        start = _signup(by, "pinon-health", end)
        deals.append(_resale(
            "ctr-pinon", "hearthstone", "pinon-health", start, 12, "churned", 140, "business",
            PARTNER_DISCOUNT["select"], 35, "USD", "monthly", "net_30", "true_up",
            "Home-health laptops on a month-to-month resale. The nonprofit left and the seats went with it.",
            end=_churn(by, "pinon-health", end),
        ))

    if has("calder-county"):
        start = _signup(by, "calder-county", end)
        to_hearth = start + timedelta(days=60)
        in_house = end - timedelta(days=60)
        deals.append(_resale(
            "ctr-calder-harbourline", "harbourline", "calder-county", start, 12, "expired", 1200, "business",
            PARTNER_DISCOUNT["premier"], 30, "CAD", "annual_upfront", "net_45", "true_up",
            "Harbourline resold a Canadian pool seat block, then the county changed partners.",
            end=to_hearth,
        ))
        deals.append(_resale(
            "ctr-calder-hearthstone", "hearthstone", "calder-county", to_hearth, 12, "expired", 1300, "business",
            PARTNER_DISCOUNT["select"], 35, "USD", "quarterly", "net_45", "true_up",
            "Hearthstone ran the county until the IT director hired a small SOC and took the paper direct.",
            end=in_house,
        ))
        discount = volume_discount(1600)
        deals.append(_deal(
            "ctr-calder-direct", "direct", APPARITION, "calder-county", in_house, 12, "active", 1600, "business",
            discount, "USD", "quarterly", "net_45", "true_up", 1,
            "Direct county contract sized for a rollout that is still short of the seats.",
        ))

    if has("lakeshore"):
        start = _signup(by, "lakeshore", end)
        renewed_end = add_months(start, 12)
        first = _deal(
            "ctr-lakeshore-1", "direct", APPARITION, "lakeshore", start, 12, "renewed", 2600, "enterprise",
            volume_discount(2600), "USD", "annual_upfront", "net_60", "true_up", 0,
            "First enterprise term for the hospital system, trued up at renewal.",
            end=renewed_end,
        )
        current = _deal(
            "ctr-lakeshore-2", "direct", APPARITION, "lakeshore", renewed_end, 12, "active", 2600, "enterprise",
            volume_discount(2600), "USD", "annual_upfront", "net_60", "true_up", 1,
            "Renewed direct. A wing opened mid-term and the seat count has not caught the wards yet.",
        )
        _amend(current, end - timedelta(days=80), 2900, "Added the fourth hospital's clinical workstations.")
        deals.extend([first, current])

    if has("redkettle"):
        start = _signup(by, "redkettle", end)
        deal = _deal(
            "ctr-redkettle", "direct", APPARITION, "redkettle", start, 24, "active", 1400, "enterprise",
            volume_discount(1400), "USD", "monthly", "net_30", "monthly", 1,
            "Direct enterprise paper. Northwatch co-manages detection, but the license is Apparition's. Holiday registers run past the seats.",
        )
        _amend(deal, add_months(start, 8), 1600, "Holiday register uplift before the November peak.")
        deals.append(deal)

    if has("hartmoor"):
        start = _signup(by, "hartmoor", end)
        renewed_end = add_months(start, 12)
        deals.append(_deal(
            "ctr-hartmoor-1", "direct", APPARITION, "hartmoor", start, 12, "renewed", 3200, "enterprise",
            volume_discount(3200), "USD", "annual_upfront", "net_60", "true_up", 0,
            "Utility-wide enterprise term. Northwatch covered nights; the license was always direct.",
            end=renewed_end,
        ))
        current_end = add_months(renewed_end, 12)
        deals.append(_deal(
            "ctr-hartmoor-2", "direct", APPARITION, "hartmoor", renewed_end, 12, "active", 3200, "enterprise",
            volume_discount(3200), "USD", "annual_upfront", "net_60", "true_up", 1,
            "Current direct term. The control rooms never filled every purchased seat.",
            end=current_end,
        ))
        deals.append(_deal(
            "ctr-hartmoor-next", "direct", APPARITION, "hartmoor", current_end, 36, "in_negotiation", 2800,
            "enterprise", 28, "USD", "annual_upfront", "net_60", "true_up", 0,
            "A smaller three-year renewal is with procurement. It is not booked.",
        ))

    if has("blackbriar"):
        start = _signup(by, "blackbriar", end)
        renewed_end = add_months(start, 12)
        deals.append(_deal(
            "ctr-blackbriar-1", "direct", APPARITION, "blackbriar", start, 12, "renewed", 2500, "business",
            volume_discount(2500), "USD", "annual_upfront", "net_45", "true_up", 0,
            "Campus-wide business term, including labs that sit idle in the summer.",
            end=renewed_end,
        ))
        current = _deal(
            "ctr-blackbriar-2", "direct", APPARITION, "blackbriar", renewed_end, 24, "active", 2500, "business",
            volume_discount(2500), "USD", "annual_upfront", "net_45", "true_up", 1,
            "Renewed with a summer downsell that still leaves a large block of shelfware.",
        )
        _amend(current, end - timedelta(days=18), 2200, "Released unused summer lab seats.")
        deals.extend([current])

    if has("niederbach"):
        deals.append(_deal(
            "ctr-niederbach", "direct", APPARITION, "niederbach", _signup(by, "niederbach", end), 36, "active",
            2400, "enterprise", volume_discount(2400), "EUR", "annual_upfront", "net_60", "true_up", 1,
            "Direct euro contract. Greywater watches nights; Stuttgart still pays Apparition.",
        ))

    if has("cinderwell"):
        deals.append(_resale(
            "ctr-cinderwell", "greywater", "cinderwell", _signup(by, "cinderwell", end), 24, "active", 1100,
            "business", PARTNER_DISCOUNT["premier"], 25, "GBP", "quarterly", "net_45", "true_up",
            "Greywater bundles the polytechnic. Summer term leaves a lot of the seats dark.",
        ))

    if has("pampas-mercado"):
        deals.append(_deal(
            "ctr-pampas", "direct", APPARITION, "pampas-mercado", _signup(by, "pampas-mercado", end), 24, "active",
            1900, "business", volume_discount(1900), "USD", "quarterly", "net_45", "true_up", 1,
            "Billed in USD. The grocer bought coverage for stores that are not instrumented yet.",
        ))

    if has("kinabalu"):
        deals.append(_resale(
            "ctr-kinabalu", "lantern", "kinabalu", _signup(by, "kinabalu", end), 12, "active", 140, "starter",
            PARTNER_DISCOUNT["select"], 40, "SGD", "monthly", "net_30", "monthly",
            "Lantern resells a small starter block. Hiring has already passed it.",
        ))

    if has("harbourline"):
        start = _signup(by, "harbourline", end)
        finish = add_months(start, 12)
        deals.append(_deal(
            "ctr-harbourline-direct", "direct", APPARITION, "harbourline", start, 12, "active", 2000, "mssp",
            volume_discount(2000), "CAD", "annual_upfront", "net_45", "true_up", 1,
            "The MSSP's own sensors, bought direct in Canadian dollars. This is not the Calder resale.",
            end=finish,
        ))
        deals.append(_deal(
            "ctr-harbourline-next", "direct", APPARITION, "harbourline", finish, 24, "in_negotiation", 2000, "mssp",
            volume_discount(2000), "CAD", "annual_upfront", "net_45", "true_up", 0,
            "Renewal of the MSSP's own estate is with their finance desk and is not booked.",
        ))

    if has("glassfinch"):
        start = _signup(by, "glassfinch", end)
        deals.append(_deal(
            "ctr-glassfinch", "direct", APPARITION, "glassfinch", start, 12, "active", 160, "starter", 0, "USD",
            "monthly", "net_30", "monthly", 0,
            "Month-to-month starter while the founders are still imaging laptops. Most seats are shelfware.",
        ))
        deals.append(_deal(
            "ctr-glassfinch-next", "direct", APPARITION, "glassfinch", add_months(start, 3), 24, "in_negotiation",
            200, "business", volume_discount(200), "USD", "annual_upfront", "net_30", "true_up", 0,
            "A two-year business quote is unsigned. It does not count as ARR.",
        ))

    if has("hearth-twine"):
        deals.append(_resale(
            "ctr-hearth-twine", "copperline", "hearth-twine", _signup(by, "hearth-twine", end), 12, "churned",
            50, "starter", PARTNER_DISCOUNT["registered"], 15, "USD", "monthly", "net_30", "true_up",
            "A thin resale for a shop that closed. Copperline never operated the tenant.",
            end=_churn(by, "hearth-twine", end),
        ))

    deals.extend(_partner_deals(by, end))
    return _materialize(deals, end)


def _partner_deals(customers: dict, end: date) -> list[_Deal]:
    """Wholesale commits. Customer licenses that bill direct are not in these pools."""
    deals = []
    hearth_start = end - timedelta(days=700)
    hearth = _deal(
        "ctr-hearthstone-pool", "msp_partner", APPARITION, "hearthstone", hearth_start, 36, "active", 2500,
        "business", PARTNER_DISCOUNT["select"], "USD", "quarterly", "net_45", "monthly", 1,
        "Select-tier pooled commit across Hearthstone's book. They resell more seats than this pool holds.",
    )
    if "kestrel-holm" in customers:
        switched = _signup(customers, "kestrel-holm", end, 120)
        _amend(hearth, switched, 2700, "Raised the commit when Kestrel & Holm moved off Copperline.")
    deals.append(hearth)

    grey = _deal(
        "ctr-greywater-pool", "msp_partner", APPARITION, "greywater", end - timedelta(days=500), 24, "active", 1500,
        "business", PARTNER_DISCOUNT["premier"], "GBP", "annual_upfront", "net_60", "true_up", 1,
        "Premier wholesale pool in pounds. It covers Cinderwell only; Niederbach pays Apparition direct.",
    )
    deals.append(grey)

    lantern = _deal(
        "ctr-lantern-pool", "msp_partner", APPARITION, "lantern", end - timedelta(days=400), 24, "active", 220,
        "starter", PARTNER_DISCOUNT["select"], "SGD", "monthly", "net_30", "monthly", 1,
        "Singapore starter pool. The studio is over its own seats and still inside this commit.",
    )
    deals.append(lantern)

    copper = _deal(
        "ctr-copperline-pool", "msp_partner", APPARITION, "copperline", end - timedelta(days=600), 36, "active", 800,
        "business", PARTNER_DISCOUNT["registered"], "USD", "annual_upfront", "net_30", "true_up", 1,
        "Registered reseller commit. Copperline does not run a SOC; the minimum stays after the law firm left.",
    )
    if "kestrel-holm" in customers:
        _amend(copper, _signup(customers, "kestrel-holm", end, 120), 400, "Cut the commit after Kestrel & Holm moved to Hearthstone.")
    deals.append(copper)

    deals.append(_deal(
        "ctr-harbourline-pool", "msp_partner", APPARITION, "harbourline", end - timedelta(days=360), 24, "active", 900,
        "business", PARTNER_DISCOUNT["premier"], "CAD", "annual_upfront", "net_60", "true_up", 1,
        "Premier pool that used to carry Calder County. The county left, and the commit did not.",
    ))
    deals.append(_deal(
        "ctr-northwatch-nfr", "msp_partner", APPARITION, "northwatch", end - timedelta(days=900), 36, "active", 200,
        "enterprise", PARTNER_DISCOUNT["premier"], "USD", "annual_upfront", "net_45", "true_up", 1,
        "Not-for-resale lab seats. Lakeshore and Red Kettle stay on their own direct contracts.",
    ))
    return deals


def _seats_on(deal: _Deal, day: date) -> int:
    seats = deal.changes[0][1] if deal.changes else deal.seats
    for effective, _before, after, _reason in deal.changes:
        if effective <= day:
            seats = after
    return seats


def _materialize(deals: list[_Deal], as_of: date):
    contracts = []
    changes = []
    invoices = []
    payments = []
    for deal in deals:
        arr = annual_recurring(deal.price, deal.seats)
        tcv = contract_value(deal.price, deal.seats, deal.term_months)
        contracts.append({
            "contract_id": deal.contract_id,
            "contract_type": deal.contract_type,
            "seller": deal.seller,
            "buyer": deal.buyer,
            "start_date": deal.start.isoformat(),
            "end_date": deal.end.isoformat() if deal.end else None,
            "term_months": deal.term_months,
            "auto_renew": deal.auto_renew,
            "status": deal.status,
            "licensed_seats": deal.seats,
            "price_per_seat_per_month": _text(deal.price),
            "list_price": _text(deal.list_price),
            "discount_pct": _pct(deal.discount_pct),
            "billing_frequency": deal.billing_frequency,
            "payment_terms": deal.payment_terms,
            "currency": deal.currency,
            "total_contract_value": _text(tcv),
            "annual_recurring_revenue": _text(arr),
            "overage_policy": deal.overage_policy,
            "plan": deal.plan,
            "description": deal.description,
        })
        for index, (effective, before, after, reason) in enumerate(deal.changes, start=1):
            changes.append({
                "change_id": f"{deal.contract_id}-seat-{index}",
                "contract_id": deal.contract_id,
                "effective_date": effective.isoformat(),
                "seats_before": before,
                "seats_after": after,
                "reason": reason,
            })
        if deal.status == "in_negotiation" or deal.end is None:
            continue
        step = PERIOD_MONTHS[deal.billing_frequency]
        issued = []
        cursor = deal.start
        sequence = 0
        while cursor < deal.end and cursor <= as_of:
            seats = _seats_on(deal, cursor)
            amount = contract_value(deal.price, seats, step)
            issued.append((sequence, cursor, amount))
            sequence += 1
            cursor = add_months(cursor, step)
        for effective, before, after, _reason in deal.changes:
            if after <= before or effective > as_of or effective >= deal.end:
                continue
            if deal.billing_frequency == "monthly":
                continue
            remaining = (deal.end.year - effective.year) * 12 + (deal.end.month - effective.month)
            if remaining <= 0:
                continue
            extra = contract_value(deal.price, after - before, remaining)
            issued.append((sequence, effective, extra))
            sequence += 1
        past_due = [item for item in issued if item[1] + timedelta(days=TERM_DAYS[deal.payment_terms]) < as_of]
        open_late = deal.contract_id in {"ctr-redkettle", "ctr-hartmoor-2"} and past_due
        open_late_date = past_due[-1][1] if open_late else None
        for sequence, invoice_date, amount in issued:
            due = invoice_date + timedelta(days=TERM_DAYS[deal.payment_terms])
            status, paid = _settle(deal.contract_id, sequence, invoice_date, due, as_of, open_late_date)
            invoice_id = f"{deal.contract_id}-{invoice_date.isoformat()}-{sequence}"
            invoices.append({
                "invoice_id": invoice_id,
                "contract_id": deal.contract_id,
                "invoice_date": invoice_date.isoformat(),
                "due_date": due.isoformat(),
                "amount": _text(amount),
                "currency": deal.currency,
                "paid_date": paid.isoformat() if paid else None,
                "status": status,
            })
            if paid is not None:
                payments.append({
                    "payment_id": f"pay-{invoice_id}",
                    "invoice_id": invoice_id,
                    "payment_date": paid.isoformat(),
                    "amount": _text(amount),
                    "currency": deal.currency,
                })
    return contracts, changes, invoices, payments


def _settle(contract_id: str, sequence: int, invoice_date: date, due: date, as_of: date, open_late_date: date | None):
    if due > as_of:
        return "outstanding", None
    if open_late_date is not None and invoice_date == open_late_date:
        return "late", None
    if contract_id == "ctr-northwharf" and sequence == 1:
        return "late", due + timedelta(days=12)
    if contract_id == "ctr-lakeshore-2" and sequence == 0:
        return "late", due + timedelta(days=9)
    paid = invoice_date + timedelta(days=10)
    if paid > due:
        paid = due
    return "paid", paid


def peak_active(conn, start: str, end: str) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT customer_id, MAX(active_devices) AS peak
        FROM (
            SELECT customer_id, upload_date, COUNT(DISTINCT device_id) AS active_devices
            FROM device_daily_uploads
            WHERE upload_date >= ? AND upload_date <= ?
            GROUP BY customer_id, upload_date
        )
        GROUP BY customer_id
        """,
        (start, end),
    ).fetchall()
    return {row["customer_id"]: row["peak"] for row in rows}


def _load(conn):
    contracts = [dict(row) for row in conn.execute("SELECT * FROM contracts").fetchall()]
    changes = [dict(row) for row in conn.execute("SELECT * FROM contract_seat_changes ORDER BY effective_date").fetchall()]
    invoices = [dict(row) for row in conn.execute("SELECT * FROM invoices").fetchall()]
    customers = {row["customer_id"]: dict(row) for row in conn.execute("SELECT * FROM customers").fetchall()}
    msps = {row["msp_id"]: dict(row) for row in conn.execute("SELECT * FROM msps").fetchall()}
    return contracts, changes, invoices, customers, msps


def entitlement(contracts: list[dict]) -> dict[str, dict]:
    """The contract a customer is consuming. Negotiation and closed paper do not entitle seats."""
    chosen = {}
    for row in contracts:
        if row["status"] != "active" or row["contract_type"] not in {"direct", "msp_customer"}:
            continue
        chosen[row["buyer"]] = row
    return chosen


def arr_summary(contracts: list[dict], customers: dict[str, dict], msps: dict[str, dict]) -> dict:
    """Apparition ARR is direct plus wholesale. Resale ARR is what customers pay MSPs."""
    def usd(row) -> Decimal:
        return to_usd(row["annual_recurring_revenue"], row["currency"])

    active = [row for row in contracts if row["status"] == "active"]
    apparition = [row for row in active if row["seller"] == APPARITION]
    resale = [row for row in active if row["contract_type"] == "msp_customer"]
    entitled = entitlement(contracts)

    by_customer = []
    for customer_id, row in sorted(entitled.items()):
        customer = customers.get(customer_id, {})
        by_customer.append({
            "customer_id": customer_id,
            "name": customer.get("name", customer_id),
            "industry": customer.get("industry"),
            "region": customer.get("region"),
            "arr": row["annual_recurring_revenue"],
            "arr_usd": _text(usd(row)),
            "currency": row["currency"],
            "contract_id": row["contract_id"],
        })

    industries: dict[str, Decimal] = {}
    regions: dict[str, Decimal] = {}
    for item in by_customer:
        industries[item["industry"] or "Unknown"] = industries.get(item["industry"] or "Unknown", Decimal("0")) + Decimal(item["arr_usd"])
        regions[item["region"] or "Unknown"] = regions.get(item["region"] or "Unknown", Decimal("0")) + Decimal(item["arr_usd"])

    by_msp = []
    partner_ids = sorted({row["buyer"] for row in active if row["contract_type"] == "msp_partner"})
    for msp_id in partner_ids:
        wholesale = [row for row in apparition if row["contract_type"] == "msp_partner" and row["buyer"] == msp_id]
        sold = [row for row in resale if row["seller"] == msp_id]
        by_msp.append({
            "msp_id": msp_id,
            "name": msps.get(msp_id, {}).get("name", msp_id),
            "apparition_arr_usd": _text(sum((usd(row) for row in wholesale), Decimal("0"))),
            "resale_arr_usd": _text(sum((usd(row) for row in sold), Decimal("0"))),
            "pooled_seats": sum(row["licensed_seats"] for row in wholesale),
        })

    return {
        "currency": "USD",
        "apparition_arr_usd": _text(sum((usd(row) for row in apparition), Decimal("0"))),
        "resale_arr_usd": _text(sum((usd(row) for row in resale), Decimal("0"))),
        "by_customer": by_customer,
        "by_msp": by_msp,
        "by_industry": [{"industry": key, "arr_usd": _text(value)} for key, value in sorted(industries.items())],
        "by_region": [{"region": key, "arr_usd": _text(value)} for key, value in sorted(regions.items())],
    }


def utilization_report(contracts: list[dict], peaks: dict[str, int], msps: dict[str, dict]) -> dict:
    entitled = entitlement(contracts)
    customers = []
    covered_peaks = []
    covered_seats = []
    for customer_id, row in sorted(entitled.items()):
        active = peaks.get(customer_id, 0)
        ratio = utilization(active, row["licensed_seats"])
        customers.append({
            "customer_id": customer_id,
            "contract_id": row["contract_id"],
            "contract_type": row["contract_type"],
            "seller": row["seller"],
            "active_devices": active,
            "licensed_seats": row["licensed_seats"],
            "utilization": None if ratio is None else f"{ratio:.4f}",
            "position": "over" if ratio is not None and ratio > 1 else ("shelfware" if ratio is not None and ratio < Decimal("0.85") else "within"),
        })
        covered_peaks.append(active)
        covered_seats.append(row["licensed_seats"])

    pools = []
    for row in contracts:
        if row["status"] != "active" or row["contract_type"] != "msp_partner":
            continue
        buyers = [item["customer_id"] for item in customers if item["seller"] == row["buyer"] and item["contract_type"] == "msp_customer"]
        active = sum(peaks.get(customer_id, 0) for customer_id in buyers)
        ratio = utilization(active, row["licensed_seats"])
        pools.append({
            "msp_id": row["buyer"],
            "name": msps.get(row["buyer"], {}).get("name", row["buyer"]),
            "contract_id": row["contract_id"],
            "active_devices": active,
            "licensed_seats": row["licensed_seats"],
            "utilization": None if ratio is None else f"{ratio:.4f}",
            "position": "over" if ratio is not None and ratio > 1 else ("shelfware" if ratio is not None and ratio < Decimal("0.85") else "within"),
        })

    apparition_seats = sum(
        row["licensed_seats"] for row in contracts
        if row["status"] == "active" and row["seller"] == APPARITION and row["contract_type"] in {"direct", "msp_partner"}
    )
    apparition_active = sum(covered_peaks)
    overall = utilization(apparition_active, apparition_seats)
    return {
        "definition": "Peak daily active devices over the trailing 28 days, divided by current licensed seats.",
        "overall": {
            "active_devices": apparition_active,
            "licensed_seats": apparition_seats,
            "utilization": None if overall is None else f"{overall:.4f}",
        },
        "customers": customers,
        "msps": pools,
        "over_deployed": [item["customer_id"] for item in customers if item["position"] == "over"],
    }


CONTRACT_COLUMNS = (
    "contract_id", "contract_type", "seller", "buyer", "start_date", "end_date", "term_months",
    "auto_renew", "status", "licensed_seats", "price_per_seat_per_month", "list_price", "discount_pct",
    "billing_frequency", "payment_terms", "currency", "total_contract_value", "annual_recurring_revenue",
    "overage_policy", "plan", "description",
)
CHANGE_COLUMNS = ("change_id", "contract_id", "effective_date", "seats_before", "seats_after", "reason")
INVOICE_COLUMNS = ("invoice_id", "contract_id", "invoice_date", "due_date", "amount", "currency", "paid_date", "status")
PAYMENT_COLUMNS = ("payment_id", "invoice_id", "payment_date", "amount", "currency")


def _rows(items: list[dict], columns: tuple[str, ...]) -> list[tuple]:
    return [tuple(item[column] for column in columns) for item in items]


def write_commercials(conn, customers, end: date) -> None:
    contracts, changes, invoices, payments = build_commercials(customers, end)
    conn.executemany(
        f"INSERT INTO contracts ({', '.join(CONTRACT_COLUMNS)}) VALUES ({', '.join('?' for _ in CONTRACT_COLUMNS)})",
        _rows(contracts, CONTRACT_COLUMNS),
    )
    conn.executemany(
        f"INSERT INTO contract_seat_changes ({', '.join(CHANGE_COLUMNS)}) VALUES ({', '.join('?' for _ in CHANGE_COLUMNS)})",
        _rows(changes, CHANGE_COLUMNS),
    )
    conn.executemany(
        f"INSERT INTO invoices ({', '.join(INVOICE_COLUMNS)}) VALUES ({', '.join('?' for _ in INVOICE_COLUMNS)})",
        _rows(invoices, INVOICE_COLUMNS),
    )
    conn.executemany(
        f"INSERT INTO payments ({', '.join(PAYMENT_COLUMNS)}) VALUES ({', '.join('?' for _ in PAYMENT_COLUMNS)})",
        _rows(payments, PAYMENT_COLUMNS),
    )


def finance_counts(invoices: list[dict]) -> dict:
    counts = {"paid": 0, "late": 0, "outstanding": 0}
    for row in invoices:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def scope_to_msp(bundle: dict, msp_id: str, allowed: set[str]) -> dict:
    """Keep an MSP analyst inside their wholesale contract and their customers' paper."""
    def visible(row: dict) -> bool:
        if row["seller"] == msp_id or row["buyer"] == msp_id:
            return True
        return row["contract_type"] in {"direct", "msp_customer"} and row["buyer"] in allowed

    peaks = {row["customer_id"]: row["active_devices"] for row in bundle["utilization"]["customers"]}
    contracts = [row for row in bundle["contracts"] if visible(row)]
    ids = {row["contract_id"] for row in contracts}
    invoices = [row for row in bundle["invoices"] if row["contract_id"] in ids]
    scoped = dict(bundle)
    scoped["contracts"] = contracts
    scoped["changes"] = [row for row in bundle["changes"] if row["contract_id"] in ids]
    scoped["invoices"] = invoices
    scoped["arr"] = arr_summary(contracts, bundle["customers"], bundle["msps"])
    scoped["utilization"] = utilization_report(contracts, peaks, bundle["msps"])
    scoped["invoices_summary"] = finance_counts(invoices)
    return scoped


def snapshot(conn, as_of: str) -> dict:
    """ARR, utilization, and invoice status for one as-of day. The window is 28 days."""
    as_of_day = date.fromisoformat(as_of)
    start = (as_of_day - timedelta(days=27)).isoformat()
    contracts, changes, invoices, customers, msps = _load(conn)
    peaks = peak_active(conn, start, as_of)
    return {
        "as_of": as_of,
        "window_start": start,
        "contracts": contracts,
        "changes": changes,
        "invoices": invoices,
        "customers": customers,
        "msps": msps,
        "arr": arr_summary(contracts, customers, msps),
        "utilization": utilization_report(contracts, peaks, msps),
        "invoices_summary": finance_counts(invoices),
    }
