# One-command reproduction. Each target is also an Airflow task (airflow/dags/).
export TLC_RAW_DIR ?= $(CURDIR)/data/raw
export DUCKDB_PATH ?= $(CURDIR)/data/warehouse.duckdb
export DO_NOT_TRACK = 1
# Warehouse: local (DuckDB), snowflake or databricks. Credentials come from env vars only.
export DBT_TARGET ?= local
START ?= 2023-01
END ?= 2026-10

.PHONY: all install install-warehouses download load dbt export analysis dashboard test agent clean

all: download load dbt export analysis dashboard test

install:
	pip install -r requirements.txt

install-warehouses: ## adapters for DBT_TARGET=snowflake / databricks
	pip install -r requirements-warehouses.txt

download:          ## ~24 GB of Parquet for Jan 2023 - Oct 2026
	python ingestion/download_tlc.py --start $(START) --end $(END)

load:              ## copy the Parquet files into Snowflake / Databricks raw tables (no-op on local)
	@if [ "$(DBT_TARGET)" != "local" ]; then python ingestion/load_warehouse.py --warehouse $(DBT_TARGET) --start $(START) --end $(END); fi

dbt:               ## seed, build every model and run every data test
	cd dbt && dbt seed --profiles-dir . && dbt build --profiles-dir . && dbt docs generate --profiles-dir .

export:            ## pull the mart tables from Snowflake / Databricks into local DuckDB (no-op on local)
	@if [ "$(DBT_TARGET)" != "local" ]; then python ingestion/export_marts.py --warehouse $(DBT_TARGET); fi

analysis:          ## DiD, event study, synthetic control, robustness (~30 min on 4 cores)
	python -m analysis.run_all

dashboard:         ## data files for the dashboard and Tableau / Power BI
	python -m dashboard.zone_shapes $(TLC_RAW_DIR)/taxi_zones.zip reports/extracts/zone_shapes.csv
	python -m dashboard.build_extracts

test:
	python -m pytest -q tests

agent:             ## ask the LLM agent a question: make agent Q="How did Midtown trip times change on weekdays?"
	python -m agent.agent "$(Q)"

clean:
	rm -rf dbt/target dbt/logs reports/results reports/extracts reports/figures
