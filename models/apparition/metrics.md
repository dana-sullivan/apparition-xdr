# Apparition product metrics

These definitions are what the marts implement. The simulator's own tables in `apparition_raw` (`daily_cogs`, `monthly_unit_economics`, `monthly_arr_bridge`) are a reconciliation source. Where the two differ on purpose, this file says so.

Rates live in `apparition_raw.unit_economics_rates`, loaded from `apparition-xdr/config/unit_economics.toml` plus the app's fixed FX table (USD 1, GBP 1.27, EUR 1.09, CAD 0.74, SGD 0.75).

Dollar amounts are USD unless the column says otherwise. Division by zero returns null, not zero.

## Active devices

**Business meaning.** A device is active on a day if it uploaded sensor data to the cloud that day. A row in `device_daily_uploads` is that upload. Inventory status (`online`, `offline`) does not count.

**Formula.** Daily active devices (DAD) for a customer is `count(distinct device_id)` on that day. Company DAD is the sum of customer DAD, because a device belongs to one customer.

Weekly active devices count a device once if any day in the Monday-start week has an upload. Monthly active devices do the same for the calendar month. Do not sum daily counts to get either.

**Grain.** `mart_apparition_daily_active_devices` is customer-day. Weekly and monthly marts are customer-period. Industry, region, and operating MSP are columns, so group by them for those cuts.

**Operating MSP.** A relationship covers a day when it has started and has not ended (`end_date` is exclusive). `resale_only` does not operate the tenant, so those devices stay direct (`operating_msp_id` is null). If two operating relationships overlap, the later `start_date` wins.

**Edge cases.**

- Two uploads the same device-day still count as one device.
- A device with no upload is not active, even if it is enrolled and `online`.
- Weekend DAD is much lower. Laptops go quiet. The extract ends on whatever day the loader ran, so the calendar last day will not match the console's ~18.8k when that day is a Saturday or Sunday. Busy weekdays in the same window (Monday and mid-week) are the comparison. `latest_weekday_active_devices` is only the most recent Monday–Friday, and a Friday can still be quiet.
- Churned tenants stop producing rows after they leave. They do not stay in DAD at zero; they are absent.

## License utilization

**Business meaning.** How much of the seat commit is actually checking in. Over 100% is over-deployed. Under 85% is shelfware. The console uses the same bands.

**Formula.** Peak of daily active devices across the 28 days ending on the extract's last upload day, divided by current licensed seats.

- Customer: peak of that customer's DAD, divided by seats on the active `direct` or `msp_customer` contract.
- MSP pool: sum of those peaks for customers whose resale contract is sold by that MSP, divided by the wholesale pool's seats.
- Book: sum of customer peaks, divided by seats Apparition has sold on active `direct` and `msp_partner` contracts. This is the ~80% number. It is not the average of customer utilization rates. Resale seats are not in the denominator; the pool is.

**Grain.** `mart_apparition_license_utilization`, one row per customer, per pool, and one book row (`entity_level = 'book'`).

**Edge cases.**

- The peak uses weekdays inside the window, so a weekend as-of date does not by itself crush utilization.
- A quote (`in_negotiation`) does not entitle seats.
- A churned customer with no active contract has no customer row. Their historical uploads can still sit inside someone else's window only if the contract was active; the mart keys off current paper.
- Zero seats would make utilization null. This book does not have that case.

## ARR and MRR

**Business meaning.** Annual and monthly recurring revenue Apparition bills, not the price an MSP charges onward.

**Formula.**

- A contract's ARR is `price_per_seat_per_month * seats * 12`, in the contract currency, then times the demo FX rate.
- Headline Apparition ARR is the sum of that quantity on contracts with `status = 'active'` and `seller = 'apparition'`. That is direct paper plus MSP wholesale. It is a run rate, not revenue recognized in the extract.
- MRR is ARR / 12.
- Customer `contract_arr_usd` is the active consuming contract (`direct` or `msp_customer`), converted. That is what the buyer pays, including MSP markup.
- Customer `apparition_arr_usd` is Apparition's own ARR allocated to that customer on the as-of day: the full direct amount, or a seat-weighted share of the MSP's wholesale pool. An unsold pool (no in-force resale seats) is not allocated to a customer, but it remains inside headline ARR.
- MSP `apparition_arr_usd` is the wholesale pool. MSP `resale_arr_usd` is what the MSP bills and is not Apparition revenue.

**Grain.** `mart_apparition_company_snapshot` for the book. `mart_apparition_customer_arr` per customer. `mart_apparition_msp_arr` per MSP that has a pool or resale paper.

**Edge cases.**

- Quotes are excluded.
- Closed paper (`renewed`, `expired`, `churned`) is excluded from the run rate. It still matters in the historical bridge.
- Seat history for the bridge uses amendments. The headline uses the current `annual_recurring_revenue` stored on the contract, which is already the post-amendment seat count.
- Northwatch's not-for-resale lab seats are a Apparition pool. They are in headline ARR. They are not the hospital's or the retailer's paper.

## NRR and GRR

**Business meaning.** How the Apparition ARR book moves from one month-end to the next, ignoring new logos for the retention ratios.

**Method.** Point-in-time monthly bridge on customer-level Apparition ARR (direct plus allocated wholesale), not on resale price and not on cash. The cohort view is the same ARR, grouped by the first month a customer had any.

The simulator supports this. `monthly_customer_arr` and `monthly_arr_bridge` are the app's version. The mart recomputes it.

**Formula.** Compare each month-end with the previous snapshot. The first month is compared with the day before that month, not with "nothing", so a change on the 1st is visible. The last month uses the extract's as-of date when the month is incomplete.

For each customer, missing ARR is zero.

- New: was zero, now positive.
- Churn: was positive, now zero.
- Expansion: stayed positive and grew.
- Contraction: stayed positive and shrank. A drop to zero is churn, not contraction.
- Ending = starting + new + expansion − contraction − churn.
- NRR = (starting + expansion − contraction − churn) / starting.
- GRR = (starting − contraction − churn) / starting.
- Logo churn = churned logos / starting logos.

NRR, GRR, and logo churn are null when the month opens from zero. A logo that returns from zero is new, not expansion.

**Grain.** `mart_apparition_nrr_grr` is one row per month. `mart_apparition_cohort_nrr` is one row per cohort month and later month. Lost logos stay in the cohort base at zero, so the ratio includes the loss.

**Edge cases.**

- Unsold wholesale ARR is not in any customer's snapshot, so it is not in NRR. It is in headline ARR. Do not expect NRR's ending ARR to equal headline ARR.
- A partial final month snapshots the as-of day, not a future month-end that has not happened.
- Months before the usage window still appear. The bridge starts at the first signed contract, not at the first upload.

## COGS

**Business meaning.** What it costs Apparition to take the telemetry, keep it, and let people query it, plus a share of the fixed support, SOC tooling, and threat-intel pools.

**Formula, per customer-day.**

- Ingest = ingested GB × `ingest_usd_per_gb` (0.50).
- Hot storage = hot GB × `hot_storage_usd_per_gb_month` / days in that calendar month (0.25).
- Cold storage = cold GB × `cold_storage_usd_per_gb_month` / days in the month (0.012).
- Compute = events / 1,000,000 × `compute_usd_per_million_events` (0.40). Events include identity, email, cloud, network, firewall, and third-party feeds, not only the sensor.
- Query scans = tier-weighted scanned GB × `query_usd_per_gb` (0.005). Multiples are hot 1, warm 1.5, cold 2.5, archive 4.
- Egress = downloaded GB × `egress_usd_per_gb` (0.09).
- Allocated fixed cost, only if the tenant uploaded that day:
  - threat intel is split equally across tenants that uploaded;
  - support is 40% split equally across those tenants and 60% by active devices;
  - SOC tooling follows active devices.
  - Each pool is divided by the number of days in the month first, so a day in February costs more than a day in January.

Each component is rounded to the cent, then summed into `total_cogs`.

Hot and cold GB are the lake's retention balance: plan window plus a paid add-on (Blackbriar's extra archive, Lakeshore's extra hot days). dbt does not re-derive the window. It prices the meters.

**Grain.** `mart_apparition_daily_cogs` is customer-day. `mart_apparition_monthly_margin` sums the components to customer-month.

**Edge cases.**

- A day with no upload and no in-force Apparition ARR is dropped, even if bytes are still retained. That matches the simulator. A retained archive with nobody left to bill does not hit COGS in this model.
- Egress is its own column. The app adds egress into the compute bucket (`lake_totals` sums query cost and egress cost before that lands in `daily_cogs.compute_cost`). Event compute + query scans + egress here equals that bucket. `total_cogs_ex_egress` is only for looking at transfer cost on its own.
- Rounding hot and cold separately can differ from the app's single storage rounding by a few cents over the whole extract.
- Fixed cost is large relative to a tiny fleet and small relative to the full fleet. The default extract uses the full fleet so this mix matches the app.

## Recognized revenue and gross margin

**Business meaning.** Revenue Apparition can count, minus COGS. MSP markup is not Apparition revenue.

**Formula.**

- Subscription revenue for a day = that day's allocated Apparition ARR / 365.
- Usage revenue = the lake's `overage_revenue` for the day (ingest above the seat allowance, plus the daily slice of a retention or hot add-on).
- Recognized revenue for a month = those daily amounts summed, then rounded to the cent.
- Gross margin = recognized revenue − total COGS, egress included. That matches the economics page, which folds egress into compute before it sums COGS.
- `gross_margin_pct_ex_egress` drops egress so transfer cost can be looked at on its own.

**Grain.** Customer-month on `mart_apparition_monthly_margin`. Sum customers for the company. That sum is what `mart_apparition_company_snapshot` reports.

Group by `billing_msp_id` for the wholesale book's margin. Direct customers, including ones an MSP only co-manages, have a null billing MSP and stay in the direct channel. Group by `operating_msp_id` when the question is who runs the SOC. Those two groupings answer different questions. The economics page uses billing.

**Edge cases.**

- The first and last months of the extract are partial when the window does not cover the whole month. `days` is observed days, not the calendar length. Do not annualize a partial month by multiplying by 12.
- Storage cost rises through the first retention cycle, because hot and cold balances fill. Early months look more profitable than a steady-state month. A longer extract therefore has a lower blended margin than a short one. The console's ~47% is that kind of blended or mid-ramp figure, not the margin of a single mature month. Compare `gross_margin_pct` on the snapshot with `apparition_raw.monthly_unit_economics` for the same window.
- Unsold pool ARR is not recognized on a customer, so company recognized revenue can sit below headline ARR / 365 × days.
- Negative margin is a real outcome. Lakeshore is the case the simulator is built to produce: hospital volume, long hot retention, and an enterprise price that does not cover it.

## Data lake usage

**Business meaning.** How many gigabytes moved, by the labels the metering rows carry. These rows are sizes, not payloads.

**Formula.** Sum of `gb` and `scanned_gb`.

- `direction = 'ingest'`: `gb` is uploaded. `scanned_gb` is zero.
- `direction = 'egress'`: `gb` is what left the tenant. `scanned_gb` is what the query read. Exports and API pulls take most of the scan with them. Searches take a small slice.

**Grain.** `mart_apparition_datalake_usage` is calendar day × customer × direction × source type × category × tier and the other short labels (device type, upload type, request type, initiator, retention, severity, compression, result, time range, ingest region, form factor, OS family). Hourly buckets are rolled to the day. The raw table keeps the hour when the loader did not have to collapse it.

**Edge cases.**

- Endpoint gigabytes match the sensor stream. Other sources are a deterministic share of that stream and vary by industry (banks send more identity and mail, utilities more firewall flow).
- Heartbeats are a small uncompressed slice. Process and network-connection rows carry most of the bytes.
- A daily rollup adds gigabytes. It does not change the COGS meters, which are computed before the rollup.

## Customer health

**Business meaning.** One place to see whether a logo is paying, using, and profitable.

**Grain.** `mart_apparition_customer_360`, one row per customer, including churned logos.

**Flag.** `health_flag` is the first match of:

1. `churned` when the customer status is churned.
2. `over_deployed` when trailing-28 utilization is over 100%.
3. `unprofitable` when the latest complete month's gross margin is negative.
4. `shelfware` when utilization is under 85%.
5. `healthy` otherwise.

The latest complete month is the month before the as-of date, unless the extract ends on the 1st, in which case that month is used. `open_late_invoices` counts invoices still unpaid past the due date. A paid-late invoice is not open.

The priority is a default. The utilization position and the margin ratio are separate columns if a different order is needed.

## What is intentionally not incremental

The loader replaces `apparition_raw` on every run. The usage window is a few hundred days and the marts are aggregates. An incremental model would have to know which days were regenerated, and the retention balance on a day depends on the prior window. Views for staging and intermediate, and tables for marts, rebuild cleanly and stay inside the size cap.

<!--
Semantic Layer YAML is not active. dbt Cloud Developer plan has no MetricFlow,
and a semantic_models file would be parsed. This block is a sketch for a later plan.

semantic_models:
  - name: apparition_usage
    model: ref('mart_apparition_daily_active_devices')
    defaults:
      agg_time_dimension: upload_date
    entities:
      - name: customer
        type: primary
        expr: customer_id
    measures:
      - name: active_devices
        agg: sum
        description: Daily active devices. Sum across customers. Do not sum across days for WAU or MAU.
    dimensions:
      - name: upload_date
        type: time
        type_params:
          time_granularity: day

metrics:
  - name: daily_active_devices
    type: simple
    label: Daily active devices
    type_params:
      measure: active_devices
-->
