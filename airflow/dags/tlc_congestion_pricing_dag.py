"""Airflow DAG: monthly NYC TLC ingestion -> dbt build -> causal analysis -> dashboard.

TLC publishes each month's trip files with a ~2 month lag, so the DAG runs monthly and pulls
the month two months before the logical date. Every task is idempotent: re-running a month
re-downloads only changed files and dbt rebuilds the affected tables.

Local run (no scheduler needed):
    airflow dags test tlc_congestion_pricing 2026-12-01

Environment:
    NCP_HOME       repository root (default: two levels above this file)
    TLC_RAW_DIR    landing zone for Parquet files (default: $NCP_HOME/data/raw)
    DBT_TARGET     warehouse: snowflake, databricks or local (DuckDB). Default: local
    DUCKDB_PATH    local warehouse file (default: $NCP_HOME/data/warehouse.duckdb)
    SNOWFLAKE_* / DATABRICKS_*   warehouse credentials (see ingestion/load_warehouse.py)

On Snowflake or Databricks the DAG copies the month's files into the warehouse's raw tables
(load_to_warehouse), builds dbt there, then extracts the small mart tables to a local DuckDB
file (export_marts) that the causal analysis and dashboard read. On local DuckDB, dbt reads
the Parquet files in place and the load and export steps are no-ops.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

try:  # Airflow 3
    from airflow.providers.standard.operators.bash import BashOperator
    from airflow.providers.standard.operators.python import PythonOperator
    from airflow.sdk import DAG
except ImportError:  # Airflow 2.x
    from airflow import DAG
    from airflow.operators.bash import BashOperator
    from airflow.operators.python import PythonOperator

NCP_HOME = Path(os.environ.get("NCP_HOME", Path(__file__).resolve().parents[2]))
RAW_DIR = Path(os.environ.get("TLC_RAW_DIR", NCP_HOME / "data" / "raw"))
DUCKDB_PATH = os.environ.get("DUCKDB_PATH", str(NCP_HOME / "data" / "warehouse.duckdb"))
DBT_DIR = NCP_HOME / "dbt"
DBT_TARGET = os.environ.get("DBT_TARGET", "local")
ENV = {
    **os.environ,
    "TLC_RAW_DIR": str(RAW_DIR),
    "DUCKDB_PATH": DUCKDB_PATH,
    "DBT_TARGET": DBT_TARGET,
    "DO_NOT_TRACK": "1",
}

sys.path.insert(0, str(NCP_HOME))


def _target_month(logical_date: datetime) -> str:
    """TLC publishes with a lag: the run for December loads October."""
    y, m = logical_date.year, logical_date.month - 2
    if m < 1:
        y, m = y - 1, m + 12
    return f"{y:04d}-{m:02d}"


def ingest_month(logical_date: datetime, **_):
    from ingestion.download_tlc import run

    month = _target_month(logical_date)
    missing = run(month, month, ["yellow", "fhvhv"], RAW_DIR)
    if missing:
        # Not published yet: fail so the retry policy tries again tomorrow.
        raise RuntimeError(f"TLC has not published: {missing}")


def check_landed_files(logical_date: datetime, **_):
    """Schema and volume check on the raw files before dbt reads them."""
    import duckdb

    month = _target_month(logical_date)
    con = duckdb.connect()
    for service, min_rows, required in [
        ("yellow", 1_000_000, {"tpep_pickup_datetime", "PULocationID", "trip_distance", "fare_amount"}),
        ("fhvhv", 10_000_000, {"pickup_datetime", "PULocationID", "trip_miles", "driver_pay"}),
    ]:
        f = RAW_DIR / f"{service}_tripdata_{month}.parquet"
        cols = {r[0] for r in con.execute(f"describe select * from read_parquet('{f}')").fetchall()}
        if not required <= cols:
            raise ValueError(f"{f.name} is missing columns {required - cols}")
        n = con.execute(f"select count(*) from read_parquet('{f}')").fetchone()[0]
        if n < min_rows:
            raise ValueError(f"{f.name} has only {n:,} rows")


def load_to_warehouse(logical_date: datetime, **_):
    """Copy the month's Parquet files into the warehouse's raw tables (idempotent)."""
    if DBT_TARGET == "local":
        return "local DuckDB reads the Parquet files in place; nothing to load"
    from ingestion.load_warehouse import run

    month = _target_month(logical_date)
    return run(DBT_TARGET, month, month, ["yellow", "fhvhv"], RAW_DIR)


def export_marts(**_):
    """Pull the mart tables the analysis needs from the warehouse into local DuckDB."""
    if DBT_TARGET == "local":
        return "marts are already in local DuckDB"
    from ingestion.export_marts import run

    return run(DBT_TARGET, DUCKDB_PATH)


default_args = {
    "owner": "analytics",
    "retries": 3,
    "retry_delay": timedelta(hours=24),
    "depends_on_past": False,
}

with DAG(
    dag_id="tlc_congestion_pricing",
    description="Ingest NYC TLC trips, model them in dbt and refresh the congestion-pricing impact analysis",
    schedule="0 6 15 * *",  # 15th of each month, 06:00 UTC
    start_date=datetime(2023, 3, 1),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["tlc", "dbt", "causal-inference"],
) as dag:
    ingest = PythonOperator(task_id="download_tlc_month", python_callable=ingest_month)
    check = PythonOperator(task_id="check_landed_files", python_callable=check_landed_files)
    load = PythonOperator(task_id="load_to_warehouse", python_callable=load_to_warehouse)
    export = PythonOperator(task_id="export_marts", python_callable=export_marts)

    dbt_deps_seed = BashOperator(
        task_id="dbt_seed",
        bash_command=f"cd {DBT_DIR} && dbt seed --profiles-dir .",
        env=ENV,
    )
    # dbt build = run + test in DAG order; a failing data test stops downstream models.
    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"cd {DBT_DIR} && dbt build --profiles-dir .",
        env=ENV,
    )
    dbt_docs = BashOperator(
        task_id="dbt_docs_generate",
        bash_command=f"cd {DBT_DIR} && dbt docs generate --profiles-dir .",
        env=ENV,
    )
    analysis = BashOperator(
        task_id="run_causal_analysis",
        bash_command=f"cd {NCP_HOME} && python -m analysis.run_all",
        env=ENV,
    )
    dashboard = BashOperator(
        task_id="build_dashboard_extracts",
        bash_command=f"cd {NCP_HOME} && python -m dashboard.build_extracts",
        env=ENV,
    )

    ingest >> check >> load >> dbt_deps_seed >> dbt_build >> [dbt_docs, export]
    export >> analysis >> dashboard
