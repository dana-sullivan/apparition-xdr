# Working in this repository

`dana-sullivan/apparition-xdr` is the Apparition XDR mock application and the generator for its synthetic data and telemetry. It is a local simulation. Hosts, alerts, incidents, customers, contracts, and audit events are fixture data.

The dbt analytics project lives in `dana-sullivan/xdr-analytics` (https://github.com/dana-sullivan/xdr-analytics). Do not add `dbt_project.yml`, `packages.yml`, `models/`, `macros/`, `seeds/`, `snapshots/`, or `analyses/` here.

## Layout

- `apparition/` — server, UI, API, and telemetry. Run it with `python -m apparition`.
- `simulator/` — synthetic console actions and device telemetry. Run it with `python -m simulator` or `python -m simulator.devices`.
- `analytics/` — generates an extract and loads Postgres schema `apparition_raw` for `xdr-analytics`.
- `config/unit_economics.toml` — cost rates the simulator and the loader share.
- `schema.sql` — Postgres DDL for the raw extract.
- `tests/` — the pytest suite. Run it from the repository root.

Imports are top-level packages (`apparition`, `simulator`) resolved from the repository root. Keep requirements, pytest config, and tests at the root. Do not put the application back under an `apparition-xdr/` directory.

## Run and test

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest
python -m apparition
```

The console listens on http://127.0.0.1:8741. Demo usernames, passwords, and API keys are public and listed in `README.md`.

## Constraints

- Bind to `127.0.0.1` unless `APPARITION_ALLOW_REMOTE_BIND=1` is set on purpose.
- Keep databases and logs under `data/` inside this repository. `APPARITION_DATA_DIR` must not resolve outside it.
- Leave webhook and syslog forwarding off unless the task is specifically about those opt-in settings.
- The running process does not scan networks, isolate machines, collect files, or call external services.
- Passwords and API keys are not written to telemetry.
- The simulator talks only to localhost unless `--allow-remote` is passed, and it stops on its own.
