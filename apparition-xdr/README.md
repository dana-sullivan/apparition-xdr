# Apparition XDR

Apparition is a **local simulation** of an extended detection and response console. It exists so people and agents can sign in, press the buttons, and produce realistic audit events.

It does not scan networks, isolate machines, collect files, or talk to a real sensor. Every host, alert, and incident is fixture data. Scan and forensics actions store a canned result and nothing else.

## Safety

The console is meant to run on a machine you care about. These limits are on by default:

- **Local bind.** The server listens on `127.0.0.1` only. It refuses `0.0.0.0` and any other address unless you set `APPARITION_ALLOW_REMOTE_BIND=1`. That switch prints a warning. Leave it unset: it exposes the console and these published demo passwords on the network.
- **Dependencies stay in the project.** Create a virtualenv in this folder and install there. The app does not install anything globally, does not need sudo, and does not register a service, login item, or launch agent. Stop it with Ctrl+C.
- **Logs are size-capped.** The telemetry file rotates at 100 MB. Ten files are kept in total (the active log plus nine backups), about 1 GB. The SQLite copy used for queries is also capped, at 400,000 rows by default, so the query store is not the smaller limit. Both caps are configurable.
- **The simulator stops on its own.** `python -m simulator` performs 20 actions, waits 2 seconds between them, and always stops within 180 seconds. It only talks to localhost unless you pass `--allow-remote`.
- **No outbound traffic unless you opt in.** The running process does not call webhooks, syslog, update servers, or font CDNs. Webhook and syslog forwarding stay off until you set `APPARITION_WEBHOOK_URL` or `APPARITION_SYSLOG_HOST`. A configured webhook is requested once and redirects are not followed. API docs are served by this process.
- **Files stay in the project.** The database and logs go under `data/`. `APPARITION_DATA_DIR` is refused if it resolves outside this folder. `.env` is read only from the project root.
- **Simulated client addresses.** `X-Apparition-Client-Ip` is recorded only when the TCP peer is localhost, so the persona simulator can show a different lab address per user. Any other client is logged as the real peer.

`pip install` during setup downloads packages from PyPI. That is the install step, not the running app.

## Run on macOS

From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m apparition
```

Then open [http://127.0.0.1:8741](http://127.0.0.1:8741).

Linux is the same. If `python3 -m venv` says `ensurepip` is missing, install your OS `python3-venv` package first (that is an OS prerequisite, not something Apparition does). On Windows:

```bat
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m apparition
```

Optional flags: `python -m apparition --port 8741 --host 127.0.0.1`.

To start over, stop the server and delete the `data/` directory.

## Demo credentials

These passwords are public. Do not reuse them.

| Role | Username | Password | API key |
| --- | --- | --- | --- |
| admin | admin | ApparitionAdmin!24 | hk_demo_admin_7f3a9c2e1b84 |
| analyst | analyst | ApparitionAnalyst!24 | hk_demo_analyst_4e8d1a6c0f52 |
| viewer | viewer | ApparitionViewer!24 | hk_demo_viewer_9b2c5e7d3a16 |

Viewers can read. Analysts can work alerts, endpoints, and incidents. Admins can also create users, change roles, and rotate API keys. A denial is stored in telemetry. You cannot remove the last active admin or change your own role.

### SOC personas

These accounts are created on startup if they are missing. Tier 1 analysts acknowledge, assign, and escalate. Tier 2 and incident responders can close alerts and isolate hosts. Hunters scan and record placeholder forensics. Detection engineers read and annotate. The SOC manager can do the response work and see the roster. Platform admins manage users and API keys. Auditors, executives, and the MSSP account are read-only; an auditor can also open the user roster. Attempts outside a role are denied and written to telemetry.

| Role | Username | Password | Email |
| --- | --- | --- | --- |
| SOC Analyst Tier 1 | t1-maya | Apparition-Maya!24 | maya.chen@apparition.example |
| SOC Analyst Tier 1 | t1-luis | Apparition-Luis!24 | luis.ortega@apparition.example |
| SOC Analyst Tier 1 | t1-priya | Apparition-Priya!24 | priya.shah@apparition.example |
| SOC Analyst Tier 2 | t2-noah | Apparition-Noah!24 | noah.okonkwo@apparition.example |
| Threat Hunter | hunt-elena | Apparition-Elena!24 | elena.voss@apparition.example |
| Incident Responder | ir-samir | Apparition-Samir!24 | samir.haddad@apparition.example |
| Detection Engineer | det-grace | Apparition-Grace!24 | grace.ivers@apparition.example |
| SOC Manager | mgr-quinn | Apparition-Quinn!24 | quinn.adler@apparition.example |
| Platform Admin | plat-robin | Apparition-Robin!24 | robin.cho@apparition.example |
| Compliance Auditor | audit-casey | Apparition-Casey!24 | casey.nguyen@apparition.example |
| Executive Viewer | exec-morgan | Apparition-Morgan!24 | morgan.blake@apparition.example |
| MSSP Viewer | mssp-riley | Apparition-Riley!24 | riley.park@apparition.example |
| MSP Analyst (Hearthstone) | msp-owen | Apparition-Owen!24 | owen.pell@hearthstone.example |
| MSP Analyst (Northwatch) | msp-ada | Apparition-Ada!24 | ada.brennan@northwatch.example |

API keys for these accounts use the `hk_demo_` prefix and are visible to a platform admin under Settings. The Users page shows role, last login, login history, and activity counts.

## Using the console

- **Dashboard** shows open alerts, severity, a seven-day count, and endpoint posture.
- **Alerts** can be acknowledged, assigned, escalated, or closed.
- **Endpoints** can be isolated, released, scanned, or given a forensic note. The scan waits a fraction of a second and writes a placeholder result. `files_collected` is always 0.
- **Incidents** can be created, updated, and annotated.
- **Usage** shows simulated customers, a daily active device chart, and a filter for direct tenants or one MSP.
- **MSPs** lists the fictional providers and which customers they have covered, including relationships that have already ended.
- **Users** shows each account's role, last login, login history, and activity count.
- **Settings** shows the bind address, log cap, and forwarding state. Platform admins manage users and API keys here.
- **Telemetry** is the audit table. Filter by actor, action, result, source, and time.
- **Log out** is in the top bar.

The banner on every page says this is a simulation.

## Agent quickstart

Interactive docs (no CDN): [http://127.0.0.1:8741/docs](http://127.0.0.1:8741/docs)

OpenAPI spec: [http://127.0.0.1:8741/openapi.json](http://127.0.0.1:8741/openapi.json)

Send `X-API-Key` or `Authorization: Bearer <token>`. Successful JSON is `{"ok": true, "data": ...}`. Errors are `{"ok": false, "error": {"code": "...", "message": "..."}}`.

```bash
# Session token
curl -s -X POST http://127.0.0.1:8741/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"ApparitionAnalyst!24"}'

# List alerts with the seeded analyst key
curl -s http://127.0.0.1:8741/api/v1/alerts \
  -H 'X-API-Key: hk_demo_analyst_4e8d1a6c0f52'

# Acknowledge alert 1
curl -s -X POST http://127.0.0.1:8741/api/v1/alerts/1/acknowledge \
  -H 'X-API-Key: hk_demo_analyst_4e8d1a6c0f52' \
  -H 'Content-Type: application/json' \
  -d '{}'

# Flag a host isolated, then record a canned scan
curl -s -X POST http://127.0.0.1:8741/api/v1/hosts/1/isolate \
  -H 'X-API-Key: hk_demo_analyst_4e8d1a6c0f52'
curl -s -X POST http://127.0.0.1:8741/api/v1/hosts/1/scan \
  -H 'X-API-Key: hk_demo_analyst_4e8d1a6c0f52'

# Open a case and add a note
curl -s -X POST http://127.0.0.1:8741/api/v1/incidents \
  -H 'X-API-Key: hk_demo_analyst_4e8d1a6c0f52' \
  -H 'Content-Type: application/json' \
  -d '{"title":"API case","severity":"low","summary":"Opened by an agent."}'

# Read the audit log
curl -s 'http://127.0.0.1:8741/api/v1/telemetry?actor=analyst&action=alert.acknowledge' \
  -H 'X-API-Key: hk_demo_analyst_4e8d1a6c0f52'

# A viewer attempting the same acknowledge is denied and recorded
curl -s -X POST http://127.0.0.1:8741/api/v1/alerts/1/acknowledge \
  -H 'X-API-Key: hk_demo_viewer_9b2c5e7d3a16'
```

On Windows, call `curl.exe` so PowerShell does not substitute its alias.

Other routes follow the same shape: assign (`POST /api/v1/alerts/{id}/assign` with `assignee_id`), escalate, close, release (`POST /api/v1/hosts/{id}/release`), forensics, incident `PATCH`, notes, and admin user routes under `/api/v1/users`. `GET /api/v1/health` needs no credential and reports `"scanning": false`.

Each event has `timestamp` (ISO 8601 UTC), `actor`, `source` (`ui` or `api`), `source_ip` (the direct peer, not a forwarded header), `user_agent`, `action`, `target`, `result` (`success`, `failure`, or `denied`), `session_id`, and `request_id`. Passwords and API keys are not written to the log. The UI sends `X-Apparition-Source: ui` so a click is distinguishable from an agent call.

## Telemetry files

With the defaults, events are appended to:

```text
data/telemetry.jsonl
```

Rotated files are `data/telemetry.jsonl.1` through `data/telemetry.jsonl.9`. The query API and the Telemetry page read `data/apparition.db`, which keeps the newest 400,000 events. The JSONL file is the append-only copy and can still hold older lines until rotation.

## Customer usage and active devices

This is still simulated. A **device is active on a day if it uploaded sensor data that day** (a check-in written into `device_daily_uploads`). Weekly and monthly active devices count a device once in that period if any of those days has an upload.

Each customer is a fictional organization, not a real company: a New England community bank, a Pacific Northwest credit union, a Midwest hospital system, a Chicago law firm, a Texas retailer, a Vermont university, a Colorado county, an Oklahoma utility, a German machine builder, a Manchester polytechnic, an Argentine grocer, a Singapore startup, a Halifax MSSP, and a Boulder startup, plus two that have already left. The record stores customer id, name, industry, region, country, city, employee count, plan, signup date, status, and a one-line description. Device counts follow headcount and industry (hospitals and banks have many shared or assigned endpoints, startups are mostly MacBooks, the MSSP's sensors cover a managed estate larger than its own staff). Check-ins follow the same personality: hospitals and the utility stay busy overnight, the law firm and the county go quiet on weekends, the university dips in summer, and the retailers pick up from mid-November. Laptops are quieter on weekends, servers stay up, new customers ramp over their first three weeks, and a customer occasionally has a one-day outage. Sensor versions move from 1.4.2 toward 1.6.2.

```bash
python -m simulator.devices --backfill-days 180
python -m simulator.devices --today
python -m simulator.devices --export-csv
python -m simulator.devices --backfill-days 30 --customers 8 --device-scale 0.25 --target-mb 100
```

`--backfill-days` rebuilds history inside `data/` only. It does not open a network connection. `--target-mb` can grow the JSONL files up to 10240 MB and then stops. Defaults are 16 customers at full fleet size. Override them with `--customers`, `--device-scale`, `APPARITION_CUSTOMER_COUNT`, and `APPARITION_DEVICE_SCALE`.

Files:

- `data/usage.db` stores customers, devices, and uploads for the API.
- `data/device_uploads/uploads-YYYY-MM.jsonl` is the raw stream.
- `data/exports/*.csv` is written by `--export-csv`.
- `schema.sql` is the Postgres `CREATE TABLE` script, including a query that counts daily active devices.

## Service providers

Six fictional partners sit beside the customers. Hearthstone Regional IT in Portland is a regional MSP for community banks, the credit union, the law firm, and (for a while) the county and the home-health nonprofit. Northwatch MDR in Denver is a national after-hours and co-managed desk for the hospital and the Texas retailer. Greywater Signal in Manchester fully manages the polytechnic and covers nights for the German plant. Lantern Pacific in Singapore manages the small product studio. Copperline Partners in Dallas only resells licenses. Harbourline Managed Defense in Halifax once ran Calder County.

A relationship is fully managed, co-managed, after-hours monitoring, or resale-only. Resale-only does not operate the tenant, so those devices still count as direct. Relationships have a start and an optional end, so a customer can switch partners or take the console in-house. Billing is either direct or through the MSP.

MSP analyst accounts see only the tenants their firm operates today. Owen Pell (`msp-owen` / `Apparition-Owen!24`) is Hearthstone. Ada Brennan (`msp-ada` / `Apparition-Ada!24`) is Northwatch. Their API calls are denied for anyone else's tenant, and the denial is stored with both `msp_id` and `customer_id`.

Daily, weekly, and monthly active devices accept `msp_id` or `coverage=direct` or `coverage=msp`. The Usage page has the same filter. The MSPs page lists providers and the relationship history. `--export-csv` also writes `msps.csv` and `customer_msp_relationships.csv`. `schema.sql` includes those tables and a query for active devices by MSP.

## Contracts

Apparition is sold three ways. A **direct** contract is between Apparition and the customer. An **msp_partner** contract is Apparition selling a pooled seat commit to an MSP at a partner discount (registered 20%, select 30%, premier 40%). An **msp_customer** contract is that MSP reselling the same product, usually with a 15–40% markup and often bundled with monitoring. Co-managed and after-hours customers whose billing path is direct keep a Apparition contract; the MSP does not resell the license. Northwatch's lab seats are a not-for-resale partner commit, not the hospital's or the retailer's paper.

List price per endpoint per month is 9 USD on starter, 14 on business, 18 on enterprise, and 12 on the MSSP plan. Larger direct deals take a volume discount. Seats, term (12, 24, or 36 months), and a mid-term upsell or downsell are stored on the contract and in `contract_seat_changes`. ARR is the current seat count times the current per-seat price times 12. TCV is that price times the seats times the term. Amounts are in the contract currency. Reports convert to USD at fixed demo rates (GBP 1.27, EUR 1.09, CAD 0.74, SGD 0.75) and do not call a network.

A few long-running customers have a renewed prior term. Kestrel & Holm moved from Copperline's resale to Hearthstone. Calder County moved from Harbourline to Hearthstone and then bought direct. Pinon Home Health and Hearth & Twine churned. Glassfinch, Hartmoor, and Harbourline's own estate each have a quote still in negotiation; those quotes are not in ARR.

License utilization is the peak daily active devices over the trailing 28 days divided by current licensed seats. Above 100% is over-deployed (Lakeshore, Red Kettle, Kinabalu, and the Pemberwick bank, plus Hearthstone's pool). Well under 100% is shelfware (the university, the utility, the reseller's unused commit, Harbourline's pool after the county left). Overage is either a true-up at renewal or monthly. Invoices are monthly, quarterly, or annual upfront, on net 30, 45, or 60. Some were paid late, and a couple are still unpaid past the due date.

The Customers table shows utilization. The Contracts page lists the paper, the pools, and late invoices. `--export-csv` writes `contracts.csv`, `contract_seat_changes.csv`, `invoices.csv`, and `payments.csv`. `schema.sql` has the tables and example queries for utilization, over-deployed customers, and ARR.

- `GET /api/v1/contracts` and `GET /api/v1/contracts/{contract_id}`
- `GET /api/v1/contracts/{contract_id}/invoices`
- `GET /api/v1/contracts/summary` for ARR, invoice counts, and overall utilization
- `GET /api/v1/utilization` for customers, MSP pools, and the book

## Unit economics

COGS is derived from the upload stream, not from a second invented fleet. Each check-in has a byte count and an event count that depend on the operating system, laptop versus server, and industry. Hospitals and servers are deliberately heavy. Servers in a hospital generate on the order of a gigabyte a day; a law-firm MacBook stays near the bottom of the range.

The rates live in `config/unit_economics.toml`:

- **Ingest** is $0.50 per GB, the public AWS CloudWatch Logs ingestion price, used here as the anchor for a parsed pipeline.
- **Hot storage** is $0.25 per GB-month. S3 Standard is about $0.023; the higher rate is a planning figure for indexed telemetry. Enterprise keeps 90 days hot and a full year in total. Business keeps 30 days hot and 90 overall. Starter is 30 days hot and nothing cold.
- **Cold storage** is $0.012 per GB-month, near S3 Standard-IA.
- **Compute** is $0.40 per million events. A 128 MB Lambda running 50 ms is about $0.31 per million; the extra covers a queue and a cheap detection pass.
- **Fixed pools** are planning numbers for a vendor at a few million dollars of ARR: $10,000 a month of support, $4,000 of SOC tooling, and $6,000 of threat intel. Intel is split equally across tenants that uploaded that day. Support is 40% by tenant and 60% by active devices. Tooling follows active devices.

A day's storage cost is that day's retained gigabytes times the monthly rate, divided by the number of days in the month. Recognized revenue is Apparition's ARR divided by 365. Direct contracts recognize on the customer. An MSP pool is allocated to the customers that MSP resells to, weighted by their seats. The MSP's markup is not Apparition revenue. Gross margin is recognized revenue minus COGS.

Three outliers fall out of that model. Lakeshore Regional Health is unprofitable: hospital telemetry plus a year of hot retention costs more than the enterprise contract. Blackbriar University is high-margin shelfware: it pays for a large seat block and generates little data. Hearthstone's wholesale pool is the margin-dilutive MSP deal, pulled down by Pemberwick's chatty Windows estate at a select-tier price. Greywater's book, by comparison, stays high margin.

The growth bridge is point-in-time ARR: new logos, expansion, contraction, and churn. NRR keeps expansion. GRR does not. Logo churn is logos lost divided by logos at the start of the month. Cohort NRR follows customers from the first month they had ARR, and lost logos stay in the base at zero.

The Economics page charts revenue against COGS and lists the bridge. `GET /api/v1/economics` returns the same rollup. `--export-csv` writes `daily_cogs.csv`, `monthly_unit_economics.csv`, `monthly_customer_arr.csv`, `monthly_arr_bridge.csv`, and `cost_assumptions.csv`. `schema.sql` has example queries for gross margin by customer, COGS per active device, and NRR by cohort.

## Data lake

The lake stores metering records, not security events. A row says how many gigabytes were uploaded or downloaded, when, and from which source. It does not contain process logs, mail, packets, or any other payload. The gigabyte figures are numbers in those records.

Uploads are modeled as batches every few minutes on servers and every ten to thirty minutes on busy laptops, then stored as an hourly aggregate so the file stays modest. The default grain is one row per hour, per source, and per device class (laptop or server, and Windows, macOS, or Linux) for endpoint data. Identity, email, cloud, network, and integration rows are hourly too. Sizes move with the hour, the weekday, the industry, and the device class. Set `grain` and `detail` in `config/unit_economics.toml` to `daily` or `source` for fewer rows, or `device` for one row per device-hour when the row cap allows it. Daily ingest and hot/cold storage totals are always rolled up from those records.

Each metering row also carries short labels, not JSON. Uploads use `source_type` (`endpoint`, `identity`, `email`, `cloud`, `network`, `firewall`, `third_party`), `data_category` (`process`, `file`, `network_conn`, `dns`, `auth`, `registry`, `alert`, `vulnerability`, `inventory`, `heartbeat`), `os_family`, `device_type` (`workstation`, `laptop`, `server`, `vm`, `container`, `mobile`), `sensor_version`, `ingest_region` (`us-east`, `us-west`, `eu-west`, `eu-central`, `apac`, `sa-east`), `upload_type` (`realtime_stream`, `batch`, `backfill`, `retry`), `compression` (`gzip`, `zstd`, `none`), `severity_band` (`info`, `low`, `medium`, `high`, `critical`), `storage_tier` (`hot`, `warm`, `cold`, `archive`), `retention_tier` (`30d`, `90d`, `180d`, `365d`), `integration_vendor` (Apparition sensor, Lumen Directory, Posthorn, Nimbus Trail, Kiln Flow, Kiln Firewall, Third bell), and `status` (`success`, `partial`, `throttled`, `failed`).

Downloads use `request_type` (`search`, `threat_hunt`, `export`, `report`, `api_pull`, `investigation_timeline`), `initiator_type` (`analyst`, `msp_analyst`, `api_client`, `scheduled_job`, `automation`), `initiator_role`, the `data_category` that was queried, the `storage_tier` that was read, `result_status` (`success`, `partial`, `empty`, `failed`), and `time_range_bucket` (`1h`, `24h`, `7d`, `30d`, `90d+`).

Those labels change the numbers. Heartbeats are a small slice of endpoint volume and are uncompressed. Process and network-connection rows carry most of the bytes. A query that reads `cold` or `archive`, or that spans `30d` or `90d+`, scans more and is priced at a higher multiple of the $0.005 per GB scan rate (warm 1.5, cold 2.5, archive 4). Exports and API pulls egress most of what they scan. Egress is about $0.09 per GB, the public AWS data-transfer-out rate. Ingest, hot/cold storage, query scans, and egress all go into COGS.

Downloads are the same kind of record: analyst searches, threat hunts, exports, scheduled reports, API pulls, and investigation timelines. A search or hunt scans a slice of the lake and lets a small result leave. An export or an API pull downloads a much larger share of what it scanned.

Each tenant has its own lake. Six sources feed it: endpoint (the Apparition sensor), identity (Lumen Directory), email (Posthorn Mail), cloud (Nimbus Trail), network (Kiln Firewall), and a third-party integration feed. Endpoint gigabytes are exactly the sensor upload stream. The other sources are a fixed share of that stream and vary by industry: banks send more identity and mail, utilities more firewall flow, software companies more cloud audit, hospitals mostly endpoint.

Retention follows the plan, with a paid add-on on the contract. Business keeps 90 days. Blackbriar pays to stretch that to 180 and barely fills it, which is why that shelfware campus stays above a 90% margin. Enterprise keeps a year, 90 of them hot. Lakeshore pays to keep 180 days hot. Combined with hospital endpoint volume, that add-on is a large part of why the hospital's margin is negative. Pemberwick does not buy longer retention, but its identity, mail, and firewall feeds blow past the business allowance. Overage is billed at $0.30 per GB, under the $0.50 ingest cost, so the burst makes the Hearthstone wholesale book the margin-dilutive MSP deal.

Searches and threat hunts are simulated. A search scans a small slice of the hot tier. A hunt scans a wider slice of what is still retained. Amazon Athena's public price is $5 per TB scanned, so a query costs $0.005 per GB. Historical queries are written with the backfill. The Data Lake page and the API can run another one, which appends a query row and a telemetry event. Viewers can search. A threat hunt requires the `datalake.hunt` capability, which analysts, hunters, and the MSP analysts have.

- `GET /api/v1/datalake?customer_id=`
- `POST /api/v1/datalake/{customer_id}/search` with `{"query": "..."}`
- `POST /api/v1/datalake/{customer_id}/hunt` with the same body

`--export-csv` writes the source, entitlement, daily ingest, daily storage, and query files. `schema.sql` has queries for data-lake cost per customer and gigabytes per active device.

The Usage page and these JSON endpoints read the same definition. All of them take optional `start`, `end` (`YYYY-MM-DD`), and `customer_id`:

- `GET /api/v1/usage/daily`
- `GET /api/v1/usage/weekly`
- `GET /api/v1/usage/monthly`
- `GET /api/v1/customers` and `GET /api/v1/customers/{customer_id}/devices`

## Configuration

Environment variables or a `.env` file in the project directory. See `.env.example`. Values already set in the environment win over `.env`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `APPARITION_HOST` | `127.0.0.1` | Bind address. Anything else needs the opt-in below. |
| `APPARITION_PORT` | `8741` | TCP port. |
| `APPARITION_ALLOW_REMOTE_BIND` | unset | Set to `1` only if you accept network exposure. |
| `APPARITION_DATA_DIR` | `data` | Database and logs. Relative to the project, and refused if it points outside it. |
| `APPARITION_TELEMETRY_MAX_BYTES` | `104857600` | Rotate the active log after this many bytes (4 KB–200 MB). |
| `APPARITION_TELEMETRY_BACKUPS` | `9` | Older files to keep. Total files = backups + 1 (2–20). |
| `APPARITION_TELEMETRY_DB_MAX_ROWS` | `400000` | Rows kept in SQLite for queries (100–2,000,000). |
| `APPARITION_WEBHOOK_URL` | empty | If set, POST each event as JSON. Off by default. |
| `APPARITION_SYSLOG_HOST` | empty | If set, send each event as UDP syslog. Off by default. |
| `APPARITION_SYSLOG_PORT` | `514` | Used only when syslog is on. |
| `APPARITION_SIM_DELAY_MS` | `450` | Pause for simulated scan and forensics (0–3000). |
| `APPARITION_SESSION_HOURS` | `12` | Cookie and bearer lifetime. |
| `APPARITION_CUSTOMER_COUNT` | `16` | Customers the device backfill keeps (1–40). |
| `APPARITION_DEVICE_SCALE` | `1` | Multiplier for each customer's fleet (0.001–5). |

Request bodies larger than 100 KB are rejected.

## Simulator

With the server already running, in another terminal and the same virtualenv:

```bash
python -m simulator
```

Useful limits: `--actions 20`, `--interval 2`, `--max-seconds 180`, `--base-url http://127.0.0.1:8741`. It signs in as the three demo users, mixes reads with a few simulated writes, and includes a viewer denial. It exits when the action count or the time limit is reached, whichever comes first. `--actions` cannot exceed 2000 and `--interval` cannot be below 0.2 seconds.

Persona mode runs every seeded SOC account at once, each with its own user agent and lab source IP:

```bash
python -m simulator --personas
python -m simulator --personas t1-maya audit-casey --duration 60 --persona-interval 2 --max-seconds 90
```

The default persona run lasts 45 seconds and never longer than `--max-seconds` (180 unless you change it). Personas mix form logins, API keys, and bearer tokens, pause between actions, sometimes mistype a password, sometimes try a button their role cannot use, and sometimes log out and back in. It still refuses any base URL that is not localhost unless you pass `--allow-remote`.

## Tests

```bash
source .venv/bin/activate
python -m pytest
```

## Layout

```text
apparition/        server, UI, API, and telemetry
simulator/      optional action generator
tests/          API, role, and safety tests
data/           created on first run (gitignored)
```
