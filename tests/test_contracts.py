from datetime import date
from decimal import Decimal
from pathlib import Path

from apparition.contracts import (
    annual_recurring,
    arr_summary,
    build_commercials,
    contract_value,
    discounted,
    entitlement,
    marked_up,
    utilization,
)
from apparition.personas import PERSONAS
from apparition.usage import CUSTOMER_CATALOG, UsageStore, backfill
from tests.conftest import auth_header

END = date(2026, 11, 24)


def _book():
    contracts, changes, invoices, payments = build_commercials(CUSTOMER_CATALOG, END)
    return (
        {row["contract_id"]: row for row in contracts},
        changes,
        invoices,
        payments,
    )


def test_arr_and_tcv_use_current_seats_and_price():
    assert discounted(Decimal("18.00"), 24) == Decimal("13.68")
    assert annual_recurring(Decimal("13.68"), 2900) == Decimal("476064.00")
    assert contract_value(Decimal("13.68"), 2900, 12) == Decimal("476064.00")
    wholesale = discounted(Decimal("14.00"), 30)
    assert wholesale == Decimal("9.80")
    assert marked_up(wholesale, 35) == Decimal("13.23")
    assert annual_recurring(Decimal("13.23"), 1750) == Decimal("277830.00")
    assert annual_recurring(Decimal("9.80"), 2700) == Decimal("317520.00")
    assert contract_value(Decimal("9.80"), 2700, 36) == Decimal("952560.00")
    assert utilization(3100, 2900) > 1
    assert utilization(1400, 2200) < Decimal("0.85")
    assert utilization(0, 0) is None


def test_contract_book_matches_how_the_product_is_sold():
    book, changes, invoices, payments = _book()
    lakeshore = book["ctr-lakeshore-2"]
    assert lakeshore["status"] == "active"
    assert lakeshore["contract_type"] == "direct"
    assert lakeshore["seller"] == "apparition"
    assert lakeshore["licensed_seats"] == 2900
    assert lakeshore["price_per_seat_per_month"] == "13.68"
    assert lakeshore["annual_recurring_revenue"] == "476064.00"
    assert lakeshore["overage_policy"] == "true_up"
    assert book["ctr-lakeshore-1"]["status"] == "renewed"
    seat = next(row for row in changes if row["contract_id"] == "ctr-lakeshore-2")
    assert (seat["seats_before"], seat["seats_after"]) == (2600, 2900)

    assert book["ctr-pemberwick-2"]["annual_recurring_revenue"] == "277830.00"
    assert book["ctr-pemberwick-2"]["seller"] == "hearthstone"
    assert book["ctr-hearthstone-pool"]["contract_type"] == "msp_partner"
    assert book["ctr-hearthstone-pool"]["licensed_seats"] == 2700
    assert book["ctr-hearthstone-pool"]["discount_pct"] == "30.00"

    assert book["ctr-kestrel-copperline"]["status"] == "expired"
    assert book["ctr-kestrel-hearthstone"]["status"] == "active"
    assert book["ctr-calder-direct"]["contract_type"] == "direct"
    assert book["ctr-calder-harbourline"]["currency"] == "CAD"
    assert book["ctr-pinon"]["status"] == "churned"
    assert book["ctr-hearth-twine"]["status"] == "churned"
    assert book["ctr-glassfinch-next"]["status"] == "in_negotiation"
    assert book["ctr-hartmoor-next"]["status"] == "in_negotiation"
    assert book["ctr-redkettle"]["billing_frequency"] == "monthly"
    assert book["ctr-redkettle"]["overage_policy"] == "monthly"
    assert book["ctr-northwatch-nfr"]["buyer"] == "northwatch"

    entitled = entitlement(list(book.values()))
    active_customers = [item.customer_id for item in CUSTOMER_CATALOG if item.churn_days_ago is None]
    assert set(entitled) == set(active_customers)
    negotiating = [row for row in book.values() if row["status"] == "in_negotiation"]
    assert negotiating
    assert all(entitled[row["buyer"]]["contract_id"] != row["contract_id"] for row in negotiating)

    late_paid = [row for row in invoices if row["contract_id"] == "ctr-northwharf" and row["status"] == "late" and row["paid_date"]]
    assert late_paid
    assert late_paid[0]["paid_date"] > late_paid[0]["due_date"]
    unpaid = [row for row in invoices if row["contract_id"] == "ctr-redkettle" and row["status"] == "late" and row["paid_date"] is None]
    assert unpaid
    paid_ids = {row["invoice_id"] for row in invoices if row["paid_date"]}
    assert paid_ids == {row["invoice_id"] for row in payments}

    customers = {item.customer_id: {"name": item.name, "industry": item.industry, "region": item.region} for item in CUSTOMER_CATALOG}
    msps = {"hearthstone": {"name": "Hearthstone Regional IT"}, "northwatch": {"name": "Northwatch MDR"}}
    summary = arr_summary(list(book.values()), customers, msps)
    apparition = Decimal(summary["apparition_arr_usd"])
    direct = sum(
        (Decimal(row["annual_recurring_revenue"]) for row in book.values() if row["status"] == "active" and row["contract_type"] == "direct" and row["currency"] == "USD"),
        Decimal("0"),
    )
    # Non-USD direct and partner contracts are converted. The USD direct slice is only a part of Apparition ARR.
    assert apparition > direct
    assert Decimal(summary["resale_arr_usd"]) > 0
    by_customer = sum((Decimal(row["arr_usd"]) for row in summary["by_customer"]), Decimal("0"))
    by_industry = sum((Decimal(row["arr_usd"]) for row in summary["by_industry"]), Decimal("0"))
    assert by_customer == by_industry
    assert all(row["contract_id"] != "ctr-glassfinch-next" for row in summary["by_customer"])
    assert "lakeshore" in {row["customer_id"] for row in summary["by_customer"]}
    # Seats are sized against the full fleet: some tenants were sold short, some long.
    assert book["ctr-kinabalu"]["licensed_seats"] < 175
    assert book["ctr-lakeshore-2"]["licensed_seats"] < 3364
    assert book["ctr-blackbriar-2"]["licensed_seats"] > 1612
    assert book["ctr-hartmoor-2"]["licensed_seats"] > 2720


def test_utilization_uses_peak_active_devices(tmp_path):
    store = UsageStore(tmp_path)
    day = "2026-11-24"
    with store.connect() as conn:
        for index in range(10):
            conn.execute(
                """
                INSERT INTO device_daily_uploads (
                    upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (day, f"{day}T12:00:00Z", "lakeshore", f"lakeshore-{index}", 1000, 10, "1.6.2"),
            )
        conn.execute(
            """
            INSERT INTO contracts (
                contract_id, contract_type, seller, buyer, start_date, end_date, term_months, auto_renew,
                status, licensed_seats, price_per_seat_per_month, list_price, discount_pct, billing_frequency,
                payment_terms, currency, total_contract_value, annual_recurring_revenue, overage_policy, plan, description
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "ctr-test", "direct", "apparition", "lakeshore", "2026-01-01", "2027-01-01", 12, 1,
                "active", 8, "13.68", "18.00", "24.00", "annual_upfront", "net_60", "USD",
                "1313.28", "1313.28", "true_up", "enterprise", "Test entitlement.",
            ),
        )
        conn.execute(
            """
            INSERT INTO contracts (
                contract_id, contract_type, seller, buyer, start_date, end_date, term_months, auto_renew,
                status, licensed_seats, price_per_seat_per_month, list_price, discount_pct, billing_frequency,
                payment_terms, currency, total_contract_value, annual_recurring_revenue, overage_policy, plan, description
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "ctr-pool", "msp_partner", "apparition", "hearthstone", "2026-01-01", "2027-01-01", 12, 1,
                "active", 20, "9.80", "14.00", "30.00", "quarterly", "net_45", "USD",
                "2352.00", "2352.00", "monthly", "business", "Unused pool.",
            ),
        )
    report = store.commercials(day)
    customer = next(row for row in report["utilization"]["customers"] if row["customer_id"] == "lakeshore")
    assert customer["active_devices"] == 10
    assert customer["utilization"] == "1.2500"
    assert customer["position"] == "over"
    assert report["utilization"]["overall"]["active_devices"] == 10
    assert report["utilization"]["overall"]["licensed_seats"] == 28
    assert Decimal(report["arr"]["apparition_arr_usd"]) == Decimal("1313.28") + Decimal("2352.00")
    sql = Path(__file__).resolve().parents[1].joinpath("schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE contracts" in sql
    assert "CREATE TABLE invoices" in sql
    assert "a.active_devices > k.licensed_seats" in sql
    assert "arr_usd" in sql


def test_msp_analyst_cannot_read_another_books_contract(client, settings):
    backfill(UsageStore(settings.data_dir), days=8, customer_count=16, device_scale=0.01, target_mb=0, end=END)
    owen = next(person for person in PERSONAS if person.username == "msp-owen")
    headers = {"X-API-Key": owen.api_key}
    own = client.get("/api/v1/contracts/ctr-pemberwick-2", headers=headers)
    assert own.status_code == 200
    assert own.json()["data"]["seller"] == "hearthstone"
    denied = client.get("/api/v1/contracts/ctr-hartmoor-2", headers=headers)
    assert denied.status_code == 403
    summary = client.get("/api/v1/contracts/summary", headers=auth_header("admin"))
    assert summary.status_code == 200
    body = summary.json()["data"]
    assert Decimal(body["arr"]["apparition_arr_usd"]) > 0
    assert "lakeshore" in body["over_deployed"] or body["utilization"]["licensed_seats"] > 0
    listed = client.get("/api/v1/customers", headers=headers)
    ids = {row["customer_id"] for row in listed.json()["data"]}
    assert "pemberwick" in ids
    assert "hartmoor" not in ids
    pemberwick = next(row for row in listed.json()["data"] if row["customer_id"] == "pemberwick")
    assert pemberwick["licensed_seats"] == 1750
    assert pemberwick["entitlement_currency"] == "USD"
