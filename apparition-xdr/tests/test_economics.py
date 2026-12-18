from datetime import date
from decimal import Decimal
from pathlib import Path

from apparition.contracts import build_commercials
from apparition.economics import (
    _revenue_on,
    allocate_fixed,
    arr_bridge,
    cohort_nrr,
    forecast_book,
    gross_margin,
    load_assumptions,
    stored_gb,
    write_economics,
)
from apparition.usage import CUSTOMER_CATALOG, UsageStore

END = date(2026, 11, 24)


def test_margin_nrr_and_grr_math():
    margin, pct = gross_margin(Decimal("100"), Decimal("40"))
    assert margin == Decimal("60")
    assert pct == Decimal("0.6000")
    _, none_pct = gross_margin(Decimal("0"), Decimal("5"))
    assert none_pct is None
    bridge = arr_bridge(
        {"alpha": Decimal("100"), "bravo": Decimal("50")},
        {"alpha": Decimal("130"), "charlie": Decimal("20")},
    )
    assert bridge["starting_arr"] == Decimal("150.00")
    assert bridge["new_arr"] == Decimal("20.00")
    assert bridge["expansion_arr"] == Decimal("30.00")
    assert bridge["contraction_arr"] == Decimal("0.00")
    assert bridge["churned_arr"] == Decimal("50.00")
    assert bridge["ending_arr"] == bridge["starting_arr"] + bridge["new_arr"] + bridge["expansion_arr"] - bridge["contraction_arr"] - bridge["churned_arr"]
    assert bridge["nrr"] == "0.8667"
    assert bridge["grr"] == "0.6667"
    assert bridge["logo_churn"] == "0.5000"
    assert bridge["grr"] <= bridge["nrr"]
    cohorts = cohort_nrr({
        "2026-01": {"alpha": Decimal("100")},
        "2026-02": {"alpha": Decimal("50")},
    })
    assert cohorts[-1]["nrr"] == "0.5000"


def test_storage_split_and_fixed_allocation():
    daily = [Decimal("2"), Decimal("2"), Decimal("2"), Decimal("2")]
    hot, cold = stored_gb(daily, 3, hot_days=2, total_days=4)
    assert hot == Decimal("4")
    assert cold == Decimal("4")
    assumptions = load_assumptions()
    shares = allocate_fixed([("small", 1), ("large", 3)], 2026, 11, assumptions)
    assert shares["large"] > shares["small"]
    assert sum(shares.values()) > 0


def test_outliers_fall_out_of_the_cost_model():
    contracts, changes, _invoices, _payments = build_commercials(CUSTOMER_CATALOG, END)
    revenue, _arr = _revenue_on(END.isoformat(), contracts, changes)
    book = forecast_book()

    def month(customer_id: str) -> tuple[Decimal, Decimal]:
        direct, wholesale, _msp = revenue.get(customer_id, (Decimal(0), Decimal(0), None))
        return (direct + wholesale) * 30, book[customer_id]["daily_cogs"] * 30

    lake_rev, lake_cogs = month("lakeshore")
    assert lake_cogs > lake_rev
    briar_rev, briar_cogs = month("blackbriar")
    assert (briar_rev - briar_cogs) / briar_rev > Decimal("0.85")
    hearth_rev = Decimal(0)
    hearth_cogs = Decimal(0)
    grey_rev = Decimal(0)
    grey_cogs = Decimal(0)
    for customer_id in book:
        direct, wholesale, msp = revenue.get(customer_id, (Decimal(0), Decimal(0), None))
        rev, cogs = (direct + wholesale) * 30, book[customer_id]["daily_cogs"] * 30
        if msp == "hearthstone":
            hearth_rev += rev
            hearth_cogs += cogs
        if msp == "greywater":
            grey_rev += rev
            grey_cogs += cogs
    hearth_margin = (hearth_rev - hearth_cogs) / hearth_rev
    grey_margin = (grey_rev - grey_cogs) / grey_rev
    assert hearth_margin < Decimal("0.60")
    assert hearth_margin < grey_margin
    sql = Path(__file__).resolve().parents[1].joinpath("schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE daily_cogs" in sql
    assert "CREATE TABLE cost_assumptions" in sql
    assert "total_cogs / NULLIF(devices_active, 0)" in sql
    assert "AS nrr" in sql


def test_stored_margin_matches_the_formula(tmp_path):
    store = UsageStore(tmp_path)
    day = "2026-11-18"
    with store.connect() as conn:
        conn.execute(
            """
            INSERT INTO customers (
                customer_id, name, industry, plan, region, country, city, employee_count, description,
                device_count, signup_date, status, churned_date
            ) VALUES ('solo', 'Solo Clinic', 'Hospital', 'enterprise', 'us-midwest', 'United States', 'Toledo', 10, 'Test', 1, '2026-01-01', 'active', NULL)
            """
        )
        conn.execute(
            """
            INSERT INTO device_daily_uploads (
                upload_date, uploaded_at, customer_id, device_id, bytes_uploaded, event_count, sensor_version
            ) VALUES (?, ?, 'solo', 'solo-1', 2000000000, 1000000, '1.6.2')
            """,
            (day, f"{day}T12:00:00Z"),
        )
        conn.execute(
            """
            INSERT INTO contracts (
                contract_id, contract_type, seller, buyer, start_date, end_date, term_months, auto_renew,
                status, licensed_seats, price_per_seat_per_month, list_price, discount_pct, billing_frequency,
                payment_terms, currency, total_contract_value, annual_recurring_revenue, overage_policy, plan, description
            ) VALUES (
                'ctr-solo', 'direct', 'apparition', 'solo', '2026-01-01', '2027-01-01', 12, 1,
                'active', 10, '10.00', '18.00', '0.00', 'annual_upfront', 'net_30', 'USD',
                '1200.00', '1200.00', 'true_up', 'enterprise', 'Test'
            )
            """
        )
        write_economics(conn, date(2026, 11, 18), date(2026, 11, 18))
    report = store.economics()
    customer = report["customers"][0]
    assert customer["customer_id"] == "solo"
    expected_revenue = (Decimal("1200.00") / Decimal(365)).quantize(Decimal("0.01"))
    assert Decimal(customer["recognized_revenue"]) == expected_revenue
    assert Decimal(customer["total_cogs"]) > 0
    margin, _pct = gross_margin(Decimal(customer["recognized_revenue"]), Decimal(customer["total_cogs"]))
    assert abs(Decimal(customer["gross_margin"]) - margin) <= Decimal("0.01")
