"""Load landed TLC Parquet files into Snowflake or Databricks raw tables.

One raw table per service (tlc_raw.yellow, tlc_raw.fhvhv) with a fixed, lower-case schema
plus `filename`, the source file it came from. Each month is loaded idempotently: its rows
are deleted and the file is copied in again, so a re-run never duplicates trips.

TLC schemas drift between years (column case changes, int32 vs int64 ids, cbd_congestion_fee
added in 2025). The loader reads each file's own schema locally with pyarrow and maps it onto
the fixed table schema, casting every column and filling missing ones with NULL.

    python ingestion/load_warehouse.py --warehouse snowflake --start 2023-01 --end 2026-10
    python ingestion/load_warehouse.py --warehouse databricks --start 2025-01 --end 2025-01

Credentials come only from environment variables:
    Snowflake : SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PASSWORD, SNOWFLAKE_ROLE,
                SNOWFLAKE_WAREHOUSE, SNOWFLAKE_DATABASE
    Databricks: DATABRICKS_HOST, DATABRICKS_HTTP_PATH, DATABRICKS_TOKEN, DATABRICKS_CATALOG
                (default `workspace`)
Optional: TLC_RAW_SCHEMA (default tlc_raw), TLC_RAW_DIR (default data/raw).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from download_tlc import month_range  # noqa: E402

log = logging.getLogger("load_warehouse")
ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = Path(os.environ.get("TLC_RAW_DIR", ROOT / "data" / "raw"))
RAW_SCHEMA = os.environ.get("TLC_RAW_SCHEMA", "tlc_raw")

# Fixed raw-table schemas: column -> portable type (mapped per warehouse below).
SCHEMAS: dict[str, dict[str, str]] = {
    "yellow": {
        "vendorid": "int", "tpep_pickup_datetime": "ts", "tpep_dropoff_datetime": "ts",
        "passenger_count": "float", "trip_distance": "float", "ratecodeid": "float",
        "store_and_fwd_flag": "str", "pulocationid": "int", "dolocationid": "int",
        "payment_type": "int", "fare_amount": "float", "extra": "float", "mta_tax": "float",
        "tip_amount": "float", "tolls_amount": "float", "improvement_surcharge": "float",
        "total_amount": "float", "congestion_surcharge": "float", "airport_fee": "float",
        "cbd_congestion_fee": "float",
    },
    "fhvhv": {
        "hvfhs_license_num": "str", "dispatching_base_num": "str", "originating_base_num": "str",
        "request_datetime": "ts", "on_scene_datetime": "ts", "pickup_datetime": "ts",
        "dropoff_datetime": "ts", "pulocationid": "int", "dolocationid": "int",
        "trip_miles": "float", "trip_time": "int", "base_passenger_fare": "float",
        "tolls": "float", "bcf": "float", "sales_tax": "float", "congestion_surcharge": "float",
        "airport_fee": "float", "tips": "float", "driver_pay": "float",
        "shared_request_flag": "str", "shared_match_flag": "str", "access_a_ride_flag": "str",
        "wav_request_flag": "str", "wav_match_flag": "str", "cbd_congestion_fee": "float",
    },
}
TYPES = {
    "snowflake": {"int": "number(38,0)", "float": "double", "ts": "timestamp_ntz", "str": "varchar"},
    "databricks": {"int": "bigint", "float": "double", "ts": "timestamp_ntz", "str": "string"},
}


def file_columns(path: Path) -> dict[str, str]:
    """Lower-case column name -> the name as spelled in this file."""
    return {name.lower(): name for name in pq.read_schema(path).names}


def ddl(warehouse: str, service: str, table: str) -> str:
    t = TYPES[warehouse]
    cols = ",\n  ".join(f"{c} {t[k]}" for c, k in SCHEMAS[service].items())
    return f"create table if not exists {table} (\n  {cols},\n  filename {t['str']}\n)"


# --------------------------------------------------------------------------- Snowflake
def load_snowflake(files: list[tuple[str, Path]]) -> None:
    import snowflake.connector

    con = snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"], role=os.environ.get("SNOWFLAKE_ROLE") or None,
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
        database=os.environ.get("SNOWFLAKE_DATABASE", "NYC_TLC"),
        session_parameters={"QUERY_TAG": "nyc-congestion-pricing-load"},
    )
    cur = con.cursor()
    db = os.environ.get("SNOWFLAKE_DATABASE", "NYC_TLC")
    # The database is normally created by an admin (a least-privilege role can't create one).
    if not cur.execute("show databases like %s", (db,)).fetchall():
        cur.execute(f"create database {db}")
    cur.execute(f"use database {db}")
    cur.execute(f"create schema if not exists {RAW_SCHEMA}")
    cur.execute(f"use schema {RAW_SCHEMA}")
    cur.execute("create stage if not exists tlc_stage file_format = (type = parquet use_logical_type = true)")
    for service in SCHEMAS:
        cur.execute(ddl("snowflake", service, f"{RAW_SCHEMA}.{service}"))

    t = TYPES["snowflake"]
    for service, path in files:
        cols = file_columns(path)
        select = ",\n  ".join(
            (f'$1:"{cols[c]}"::{t[k]}' if c in cols else f"null::{t[k]}") + f" as {c}"
            for c, k in SCHEMAS[service].items()
        )
        log.info("snowflake: uploading %s", path.name)
        cur.execute(f"put 'file://{path}' @tlc_stage/{service}/ auto_compress = false overwrite = true parallel = 8")
        cur.execute(f"delete from {RAW_SCHEMA}.{service} where filename like %s", (f"%{path.name}",))
        cur.execute(
            f"copy into {RAW_SCHEMA}.{service} ({', '.join(SCHEMAS[service])}, filename)\n"
            f"from (select\n  {select},\n  metadata$filename\nfrom @tlc_stage/{service}/{path.name})\n"
            "file_format = (type = parquet use_logical_type = true) force = true"
        )
        n = cur.execute(f"select count(*) from {RAW_SCHEMA}.{service} where filename like %s",
                        (f"%{path.name}",)).fetchone()[0]
        log.info("snowflake: %s -> %s rows", path.name, f"{n:,}")
    con.close()


# --------------------------------------------------------------------------- Databricks
def load_databricks(files: list[tuple[str, Path]]) -> None:
    from databricks import sql

    catalog = os.environ.get("DATABRICKS_CATALOG", "workspace")
    host = os.environ["DATABRICKS_HOST"].removeprefix("https://").rstrip("/")
    volume = f"/Volumes/{catalog}/{RAW_SCHEMA}/landing"
    con = sql.connect(
        server_hostname=host, http_path=os.environ["DATABRICKS_HTTP_PATH"],
        access_token=os.environ["DATABRICKS_TOKEN"],
        staging_allowed_local_path=str(RAW_DIR),
    )
    cur = con.cursor()
    cur.execute(f"create schema if not exists {catalog}.{RAW_SCHEMA}")
    cur.execute(f"create volume if not exists {catalog}.{RAW_SCHEMA}.landing")
    for service in SCHEMAS:
        cur.execute(ddl("databricks", service, f"{catalog}.{RAW_SCHEMA}.{service}"))

    t = TYPES["databricks"]
    for service, path in files:
        cols = file_columns(path)
        select = ",\n  ".join(
            (f"cast(`{cols[c]}` as {t[k]})" if c in cols else f"cast(null as {t[k]})") + f" as {c}"
            for c, k in SCHEMAS[service].items()
        )
        target = f"{volume}/{service}/{path.name}"
        log.info("databricks: uploading %s", path.name)
        cur.execute(f"put '{path}' into '{target}' overwrite")
        cur.execute(f"delete from {catalog}.{RAW_SCHEMA}.{service} where filename like '%{path.name}'")
        cur.execute(
            f"copy into {catalog}.{RAW_SCHEMA}.{service}\n"
            f"from (select\n  {select},\n  _metadata.file_path as filename\nfrom '{target}')\n"
            "fileformat = parquet copy_options ('force' = 'true')"
        )
        cur.execute(f"select count(*) from {catalog}.{RAW_SCHEMA}.{service} where filename like '%{path.name}'")
        log.info("databricks: %s -> %s rows", path.name, f"{cur.fetchone()[0]:,}")
    con.close()


def run(warehouse: str, start: str, end: str, services: list[str], raw_dir: Path = RAW_DIR) -> int:
    files = []
    for month in month_range(start, end):
        for service in services:
            p = raw_dir / f"{service}_tripdata_{month}.parquet"
            if not p.exists():
                raise FileNotFoundError(f"{p} has not been downloaded yet")
            files.append((service, p))
    {"snowflake": load_snowflake, "databricks": load_databricks}[warehouse](files)
    return len(files)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--warehouse", required=True, choices=["snowflake", "databricks"])
    ap.add_argument("--start", required=True, help="first month, YYYY-MM")
    ap.add_argument("--end", required=True, help="last month, YYYY-MM")
    ap.add_argument("--services", default="yellow,fhvhv")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    n = run(a.warehouse, a.start, a.end, a.services.split(","))
    log.info("loaded %d files into %s", n, a.warehouse)


if __name__ == "__main__":
    main()
