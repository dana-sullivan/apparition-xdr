#!/usr/bin/env python3
"""Print the on-disk size of apparition_raw plus the analytics schema.

Uses the same PG* environment variables as load_to_postgres.py. The password
is not printed. DBT_SCHEMA defaults to devbot, the schema written by
dana-sullivan/xdr-analytics. This repository does not build those models.
"""

from __future__ import annotations

import os
import sys

import psycopg


def main() -> int:
    host = os.environ.get("PGHOST", "")
    user = os.environ.get("PGUSER", "")
    password = os.environ.get("PGPASSWORD", "")
    if not host or not user or not password:
        print("Set PGHOST, PGUSER, and PGPASSWORD.", file=sys.stderr)
        return 2
    port = int(os.environ.get("PGPORT", "25060"))
    dbname = os.environ.get("PGDATABASE", "defaultdb")
    sslmode = os.environ.get("PGSSLMODE", "require")
    dbt_schema = os.environ.get("DBT_SCHEMA", "devbot")
    print(f"connecting host={host} port={port} dbname={dbname} user={user} sslmode={sslmode}")
    try:
        conn = psycopg.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            dbname=dbname,
            sslmode=sslmode,
            application_name="apparition_size",
        )
    except psycopg.Error as exc:
        text = str(exc).replace(password, "***")
        print(f"postgres connection failed: {text}", file=sys.stderr)
        return 1
    with conn:
        rows = conn.execute(
            """
            SELECT n.nspname AS schema_name,
                   SUM(pg_total_relation_size(c.oid))::bigint AS bytes
            FROM pg_class AS c
            INNER JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'm', 'p')
              AND (
                n.nspname = 'apparition_raw'
                OR n.nspname = %s
                OR n.nspname LIKE %s
              )
            GROUP BY n.nspname
            ORDER BY n.nspname
            """,
            (dbt_schema, dbt_schema + r"\_%"),
        ).fetchall()
    total = 0
    for schema_name, nbytes in rows:
        total += nbytes
        print(f"schema {schema_name}: {nbytes / 1024 / 1024:.1f} MB ({nbytes} bytes)")
    print(f"total apparition_raw + {dbt_schema}*: {total / 1024 / 1024:.1f} MB ({total} bytes)")
    if total > 1024 * 1024 * 1024:
        print("over the 1024 MB cap", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
