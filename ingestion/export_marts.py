"""Copy the dbt mart tables from Snowflake or Databricks into a local DuckDB file.

The heavy work (scanning a billion trips) runs in the warehouse. The marts are aggregates
(a few million rows in total), so the causal analysis, dashboard extracts and the agent's
tests read a local copy: fast, free to query repeatedly, and identical in schema to what
the local DuckDB build produces.

    DBT_TARGET=snowflake python ingestion/export_marts.py
"""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

import duckdb
import pyarrow as pa

log = logging.getLogger("export_marts")
ROOT = Path(__file__).resolve().parents[1]
MARTS = [
    "dim_zones",
    "fct_trips_daily_zone",
    "fct_trips_hourly_segment",
    "fct_zone_weekly_panel",
    "fct_data_quality_monthly",
]


def _fetch_snowflake(table: str) -> pa.Table:
    import snowflake.connector

    db = os.environ.get("SNOWFLAKE_DATABASE", "NYC_TLC")
    with snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"], role=os.environ.get("SNOWFLAKE_ROLE") or None,
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"], database=db,
    ) as con:
        t = con.cursor().execute(f"select * from {db}.marts.{table}").fetch_arrow_all()
    # Snowflake returns upper-case names; the analysis code uses lower case.
    return t.rename_columns([c.lower() for c in t.column_names])


def _fetch_databricks(table: str) -> pa.Table:
    from databricks import sql

    catalog = os.environ.get("DATABRICKS_CATALOG", "workspace")
    with sql.connect(
        server_hostname=os.environ["DATABRICKS_HOST"].removeprefix("https://").rstrip("/"),
        http_path=os.environ["DATABRICKS_HTTP_PATH"], access_token=os.environ["DATABRICKS_TOKEN"],
    ) as con, con.cursor() as cur:
        cur.execute(f"select * from {catalog}.marts.{table}")
        return cur.fetchall_arrow()


def _plain_types(t: pa.Table) -> pa.Table:
    """Snowflake NUMBER columns arrive as decimals: make them int64 / float64 like DuckDB's."""
    fields = []
    for f in t.schema:
        if pa.types.is_decimal(f.type):
            f = f.with_type(pa.int64() if f.type.scale == 0 else pa.float64())
        fields.append(f)
    return t.cast(pa.schema(fields))


def run(warehouse: str, duckdb_path: str) -> dict[str, int]:
    fetch = {"snowflake": _fetch_snowflake, "databricks": _fetch_databricks}[warehouse]
    counts = {}
    with duckdb.connect(duckdb_path) as con:
        con.execute("create schema if not exists marts")
        for table in MARTS:
            arrow = _plain_types(fetch(table))
            con.register("incoming", arrow)
            con.execute(f"create or replace table marts.{table} as select * from incoming")
            con.unregister("incoming")
            counts[table] = arrow.num_rows
            log.info("%s.marts.%s -> %s rows", warehouse, table, f"{arrow.num_rows:,}")
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--warehouse", default=os.environ.get("DBT_TARGET", "snowflake"),
                    choices=["snowflake", "databricks"])
    ap.add_argument("--duckdb-path", default=os.environ.get("DUCKDB_PATH", str(ROOT / "data" / "marts.duckdb")))
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(a.warehouse, a.duckdb_path)


if __name__ == "__main__":
    main()
