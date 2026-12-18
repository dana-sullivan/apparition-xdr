# Apparition analytics load

This folder loads a Apparition usage extract into Postgres and points at the dbt models in `models/apparition/`.

The dbt project root is the repository root (`dbt_project.yml`). The DevBot environment in dbt Cloud builds into schema `devbot`. Sources are read from schema `apparition_raw`. Staging and intermediate models are views. Marts are tables.

## What the default extract is

16 customers, 6 MSPs, the full device fleet, 240 days ending today, hourly lake metering.

That is the full commercial book, so ARR, weekday active devices, and utilization can be checked against the console. 240 days is long enough for monthly NRR and for the retention window to fill, and it lands in the 600–900 MB band once dbt has built. The hard cap is 1024 MB, including indexes. Views do not count.

`--bigger` asks for 365 days. The loader still will not load a database that projects over the cap.

## Load

From `apparition-xdr/`, with the simulator on `PYTHONPATH` (the script adds it):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r analytics/requirements.txt

export PGHOST=your-host
export PGPORT=25060          # default if unset
export PGUSER=your-user
export PGPASSWORD=your-password
export PGDATABASE=defaultdb  # default if unset
export PGSSLMODE=require     # default if unset

python analytics/load_to_postgres.py
```

The password is never printed. The connection line shows host, port, database, user, and ssl mode only.

The loader generates the extract with the simulator, estimates Postgres size (sample of the big tables, plus an allowance for dbt marts), and refuses or downsizes before the COPY if the projection exceeds `--max-mb` (default 1024). Downsizing rolls hourly lake rows up to the day, then shortens history, and exits without loading if it still does not fit.

Useful flags:

```bash
python analytics/load_to_postgres.py --days 240 --device-scale 1 --lake-grain hourly
python analytics/load_to_postgres.py --bigger
python analytics/load_to_postgres.py --max-mb 1024
python analytics/load_to_postgres.py --skip-generate   # reload the sqlite file already in data/analytics
python analytics/load_to_postgres.py --report-size
```

The load is idempotent: it drops and recreates `apparition_raw`, then COPY-loads. Row counts are printed at the end.

SQLite and the JSONL check-ins land in `apparition-xdr/data/analytics/`, which is gitignored.

## Size

```bash
python analytics/report_db_size.py
```

Or run `analytics/report_db_size.sql` in any SQL client. Both use `pg_total_relation_size`, so heap, TOAST, and indexes are included. The script also checks schemas named `devbot` and `devbot_*`. Set `DBT_SCHEMA` if the dbt target schema is different. The default cap check fails the script when the total is over 1024 MB.

## dbt

From the repository root (the directory that contains `dbt_project.yml`):

```bash
pip install -r apparition-xdr/analytics/requirements-dbt.txt
export PGHOST=... PGPORT=... PGUSER=... PGPASSWORD=... PGDATABASE=defaultdb PGSSLMODE=require

# profiles.yml stays outside the repo (it is gitignored). Profile name is `default`.
# Leave the target schema as the dbt Cloud environment schema.
dbt build --select tag:apparition --profiles-dir /path/to/profiles
```

Do not commit `profiles.yml`. A local file should read the `PG*` environment variables and should not contain a password.

Metric definitions, formulas, grain, and edge cases are in `models/apparition/metrics.md`.

## Sanity check

```sql
select *
from devbot.mart_apparition_company_snapshot;
```

Compare with the console:

- Active devices on a busy weekday, not the calendar last day when that day is a weekend. The snapshot has the last day and the latest weekday. A Friday can still sit below the ~18.8k mid-week peak.
- Apparition ARR near $3.29M. That is direct paper plus wholesale, in USD, and it does not depend on how many devices uploaded.
- Book utilization near 80%. It is the trailing-28-day peak divided by seats Apparition has sold.
- Gross margin against `apparition_raw.monthly_unit_economics` for the same window. `gross_margin_pct` should match that table. The console's ~47% is a shorter or mid-ramp blend. A 240-day window lets hot and cold retention fill, so the blended margin is lower, and a single mature month is lower still. The app folds egress into its compute column; this model shows egress on its own, and the totals still agree.
