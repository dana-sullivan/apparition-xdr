"""Generate simulated customer device uploads. Local files only. No network calls."""

import argparse
import os
import sys

from apparition.config import Settings
from apparition.errors import ConfigError
from apparition.usage import UsageStore, append_today, backfill, directory_size


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return int(raw)


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return float(raw)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build simulated customer and device usage data inside this project's data folder."
    )
    parser.add_argument("--backfill-days", type=int, default=0, help="Generate this many days ending today.")
    parser.add_argument("--today", action="store_true", help="Append today's check-ins without wiping history.")
    parser.add_argument("--customers", type=int, default=None, help="How many customers to keep. Default 16 or APPARITION_CUSTOMER_COUNT.")
    parser.add_argument("--device-scale", type=float, default=None, help="Multiply each fleet. Default 1 or APPARITION_DEVICE_SCALE.")
    parser.add_argument("--target-mb", type=int, default=0, help="Keep writing uploads until the JSONL files reach this many MB (max 10240).")
    parser.add_argument("--export-csv", action="store_true", help="Write CSV files under data/exports for a later Postgres load.")
    args = parser.parse_args(argv)
    if not args.backfill_days and not args.today and not args.export_csv:
        parser.error("Choose --backfill-days, --today, and/or --export-csv.")
    try:
        settings = Settings.from_env()
        customers = args.customers if args.customers is not None else _int_env("APPARITION_CUSTOMER_COUNT", 16)
        scale = args.device_scale if args.device_scale is not None else _float_env("APPARITION_DEVICE_SCALE", 1.0)
        store = UsageStore(settings.data_dir)
        if args.backfill_days:
            info = backfill(
                store,
                days=args.backfill_days,
                customer_count=customers,
                device_scale=scale,
                target_mb=args.target_mb,
                progress=print,
            )
            print(
                f"backfill {info['start']} to {info['end']}: "
                f"{info['customers']} customers, {info['devices']} devices, "
                f"{info['upload_rows']} uploads, latest DAD {info['latest_active_devices']}"
            )
        if args.today:
            info = append_today(store, progress=print)
            print(f"today appended {info['appended']} uploads; latest DAD {info['latest_active_devices']}")
        if args.export_csv:
            counts = store.export_csv()
            print(f"csv {store.export_dir} {counts}")
        sizes = directory_size(store)
        print(
            f"size usage.db={sizes['usage_db_bytes']} jsonl={sizes['upload_jsonl_bytes']} "
            f"total={sizes['total_bytes']}"
        )
    except (ConfigError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
