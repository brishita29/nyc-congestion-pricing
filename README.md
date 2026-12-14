# Did NYC congestion pricing work?

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![dbt](https://img.shields.io/badge/dbt-1.10+-FF694B?logo=dbt&logoColor=white)
![Snowflake](https://img.shields.io/badge/Snowflake-29B5E8?logo=snowflake&logoColor=white)
![Databricks](https://img.shields.io/badge/Databricks-FF3621?logo=databricks&logoColor=white)
![DuckDB](https://img.shields.io/badge/DuckDB-FFF000?logo=duckdb&logoColor=black)
![Airflow](https://img.shields.io/badge/Airflow-017CEE?logo=apacheairflow&logoColor=white)

A causal-impact study of New York's Congestion Relief Zone toll (live since **5 January 2025**), built on **every** NYC TLC yellow-taxi and Uber/Lyft trip from January 2023 to October 2026: **1.09 billion trips** (1.04B after quality filters). No sampling was used.

**Headline:** trips *into* the zone got **2.2% faster** (95% CI 1.4% to 3.0%). The gain was largest in 2025 (+2.8%) and is fading in 2026 (+1.4%). Trips *within* the zone show no robust change. Fare revenue on zone-entry trips fell about **$9M in 2025**, set against **$141M** in CBD fees paid on TLC trips.

| | |
|---|---|
| Executive memo | [`docs/memo.md`](docs/memo.md) |
| Dashboard | `dashboard/index.html` plus Tableau-ready CSVs in `reports/dashboard/` |
| Walkthrough script | [`docs/walkthrough_script.md`](docs/walkthrough_script.md) |
| Full results | `reports/results/results.json`, figures in `reports/figures/` |

## Architecture

```
TLC CloudFront (monthly Parquet)
      │  Airflow DAG: tlc_congestion_pricing (monthly, 15th)
      ▼
data/raw/*.parquet ──► load_to_warehouse ──► Snowflake  ─┐
   (download + check)   (stage + COPY INTO)  Databricks ─┼─► dbt (staging → intermediate → marts
                        (local: read in place) DuckDB  ──┘        → semantic layer, 42 tests)
                                                                   │ export_marts
              ┌────────────────────────────────────────────────────┼──────────────────────────┐
              ▼                                                    ▼                          ▼
   analysis/ (DiD, imputation,                    dashboard/build_extracts.py     agent/ (Claude over the
   synthetic control, event study)                → CSV extracts + HTML dashboard dbt metric layer)
```

One dbt project runs on three warehouses, chosen with `DBT_TARGET`:

| `DBT_TARGET` | Raw data | Where dbt builds |
|---|---|---|
| `snowflake` | `ingestion/load_warehouse.py` PUTs each file to an internal stage and `COPY INTO`s `TLC_RAW.YELLOW` / `TLC_RAW.FHVHV` | Snowflake (`dbt-snowflake`) |
| `databricks` | the loader PUTs each file to a Unity Catalog volume and `COPY INTO`s Delta tables `tlc_raw.yellow` / `tlc_raw.fhvhv` | Databricks SQL warehouse (`dbt-databricks`) |
| `local` | DuckDB reads the Parquet files in place | DuckDB file (`dbt-duckdb`), no account needed |

The loader maps each year's drifting file schema (column case, int32 vs int64, the 2025 `cbd_congestion_fee` column) onto one fixed raw schema, and reloads a month idempotently (delete, then copy). Dialect differences (ISO weekday, date arithmetic, regex, date spine) live in `dbt/macros/cross_db.sql`, dispatched on the adapter, so the models themselves are warehouse-neutral. **Verified on both warehouses (Dec 2026):**

| | Snowflake | Databricks | DuckDB (local) |
|---|---|---|---|
| Raw rows loaded | 1,093,584,155 (exact match to files) | 1,093,584,155 (exact match) | read in place |
| `dbt build` | 55/55 pass, ~2 min | 55/55 pass, ~1.5 min | 55/55 pass, ~6 min |
| Valid trips in marts | 1,041,083,838 | 1,041,083,838 | 1,041,083,801 |

Snowflake and Databricks agree exactly. DuckDB differs by 37 trips in 1.04 billion, from floating-point ties at the 1–70 mph speed rule; no estimate changes.

After `dbt build`, `ingestion/export_marts.py` pulls the five mart tables (aggregates, a few million rows) into local DuckDB for the Python analysis.

### What was built, and what replaced the requested tools

| Requested | Used here | Why |
|---|---|---|
| Airflow | Airflow 3.1 DAG (`airflow/dags/`) | Runs locally; DAG parses cleanly and its tasks pass `airflow tasks test` |
| Databricks / Snowflake | **Snowflake and Databricks**, plus DuckDB as a free local target | Same dbt project, three profiles in `dbt/profiles.yml` |
| dbt | dbt-core 1.12 + dbt-snowflake, dbt-databricks, dbt-duckdb | Staging, marts, generic and singular tests, docs and a MetricFlow semantic layer |
| Tableau / Power BI | Interactive HTML dashboard + Tableau-ready CSV extracts | No licence needed; the CSVs connect straight to Tableau or Power BI |
| Loom | Written walkthrough script | Record it in five minutes with any screen recorder |

## Repository layout

```
ingestion/download_tlc.py      idempotent monthly downloader (size check, retries)
airflow/dags/                  download → check → dbt seed → dbt build → docs + analysis → extracts
dbt/
  models/staging/              typed, renamed views over the raw Parquet
  models/intermediate/         int_trips (DQ flags), CBD-fee incidence, hourly aggregate
  models/marts/                dim_zones, fct_trips_daily_zone, fct_trips_hourly_segment,
                               fct_zone_weekly_panel, fct_data_quality_monthly
  models/semantic/             semantic models + metrics (the metric layer)
  tests/                       singular tests (no fee before launch, CRZ zones in Manhattan, …)
analysis/                      did.py, imputation.py, synth.py, heterogeneity.py, figures.py, run_all.py
dashboard/                     build_extracts.py, zone_shapes.py, index.html
agent/                         metric_layer.py (safe SQL compiler), agent.py (Claude tool runner)
tests/                         pytest for the metric layer
```

## Metric layer

Defined once in `dbt/models/semantic/semantic_layer.yml` and used by both the dashboard and the agent.

| Metric | Definition |
|---|---|
| `trips` | Count of valid trips (positive time and distance, speed 1–70 mph, fare ≥ 0) |
| `avg_speed_mph` | total trip miles ÷ total trip hours |
| `avg_trip_minutes` | total trip minutes ÷ trips |
| `avg_fare` | passenger fare ÷ trips |
| `zone_fare_revenue` | sum of passenger fares (yellow: fare amount; FHVHV: base passenger fare) |
| `cbd_fee_revenue` | sum of the congestion-relief-zone fee |
| `driver_earnings` | yellow: fare + tips; FHVHV: driver pay + tips |
| `driver_earnings_per_hour` | driver earnings ÷ trip hours |

Each trip is classified by **flow**: `within_crz`, `crz_inbound`, `crz_outbound` or `outside_only` (the control group). The 38 zone IDs in the Congestion Relief Zone are derived from the data, as the zones whose internal trips carry the CBD fee, and a singular test checks that they are all in Manhattan.

## Causal design

* **Primary estimator: imputation difference-in-differences** (Borusyak, Jaravel and Spiess 2024). For each unit (service × pickup zone × flow), the model is fit on untreated weeks only, with week × service fixed effects, CRZ-specific week-of-year seasonality and a linear pre-trend. Post-launch outcomes are then imputed, and the ATT is the trip-weighted average gap. 95% CIs come from a bootstrap that resamples zones (199 draws).
* **Why not plain TWFE?** The naive event study (`reports/figures/naive_event_study.png`) shows strong pre-trends and autumn seasonality in the zone, and its pre-trend test rejects. The imputation design removes both.
* **Checks:** synthetic control (demeaned, NNLS weights, 202 donor zones, in-space placebos); placebo launch on 1 Jul 2024; randomization inference; controls that exclude the spillover ring; Uber/Lyft only; peak vs overnight hours; and breakdowns by hour, zone and borough.

## Results (Jan 2025 – Oct 2026)

| Outcome | Into zone | Within zone | Out of zone |
|---|---|---|---|
| Average speed | **+2.16%** [1.39, 2.95] | +0.54% [−0.42, 1.38] | **+1.53%** [0.51, 2.21] |
| Trips | **−3.99%** [−5.81, −2.45] | −0.47% (n.s.) | **−3.69%** |
| Fare revenue | **−2.41%** [−3.63, −0.96] | n.s. | n.s. |
| Driver earnings / hour | **+3.38%** [2.93, 3.82] | +7.0% | +4.51% |

* Inbound speed effect by year: +2.78% in 2025 and +1.38% in 2026. The monthly path is +4.9% in Jan 2025, fading to about zero by mid-2026.
* Robustness: every inbound specification lands between +1.4% and +3.5%. The placebo launch gives +0.29% [−0.14, 0.79], a null. Synthetic control gives +4.49% (placebo p = 0.09).
* By origin borough (inbound): Brooklyn +3.65%, Queens +3.21%, Bronx +3.03%, Manhattan +0.01%.
* Within-zone estimates are **not** robust: the placebo is itself significant (+1.23%), so no within-zone claim is made.
* Dollars (2025): inbound fare revenue −$9.1M on a $490M base; CBD fees on TLC trips were $141.0M over 109.9M charged trips.

### Figures

**Event study (imputation DiD), trips into the zone.** Flat before the toll, a jump in January 2025, then a slow fade.

![Event study](reports/figures/event_study.png)

**Robustness.** Every inbound specification lands between +1.4% and +3.5%; the placebo launch is a null.

![Robustness](reports/figures/robustness.png)

**Why plain TWFE was rejected.** The naive event study shows pre-trends and autumn seasonality.

![Naive event study](reports/figures/naive_event_study.png)

**Synthetic control** (202 donor zones, in-space placebos) and **effect by hour of day**:

<p float="left">
  <img src="reports/figures/synthetic_control.png" width="49%" />
  <img src="reports/figures/effect_by_hour.png" width="49%" />
</p>

## LLM agent over the metric layer

```bash
export ANTHROPIC_API_KEY=...   # or: ant auth login
python -m agent.agent "How did Midtown trip times change on weekdays?"
```

The agent (Claude Opus 5.5 via the Anthropic tool runner) has five tools: `describe_metric_layer`, `find_zones`, `query_metrics`, `compare_periods` and `get_causal_estimates`. It never writes SQL. `agent/metric_layer.py` compiles every request against whitelisted metrics and dimensions from the semantic YAML, with parameterised values, so the answers are exactly the governed definitions. It also separates descriptive before/after changes from causal estimates.

### Example agent Q&A

The questions below are the kind a stakeholder asks. Each row shows the agent tool that answers it, the dbt metric behind it, and the value that tool returns from this repo's committed results (`reports/results/results.json`, generated 14 Dec 2026). The numbers are copied from that file, not written by hand; the agent's wording around them will vary run to run.

| Stakeholder question | Tool → dbt metric | What the tool returns |
|---|---|---|
| Did trips into the zone actually get faster, or is that just the seasonal before/after change? | `get_causal_estimates(flow="crz_inbound")` → `avg_speed_mph` | **+2.16%** [1.39, 2.95], causal, versus outside-zone trips with seasonality and pre-trend removed. Synthetic control: +4.49% (placebo p = 0.09). |
| Is the gain only during tolled hours? | `get_causal_estimates` (toll-period split) → `avg_speed_mph` | Inbound peak **+2.75%** [2.14, 3.47]; overnight **+2.38%** [1.78, 3.15]. The gain is spread across the day. |
| What did the toll do to fare revenue on trips into the zone? | `get_causal_estimates(flow="crz_inbound")` → `zone_fare_revenue`, `trips` | Fare revenue **−2.41%** [−3.63, −0.96]; trips **−3.99%** [−5.81, −2.45]. |
| Are drivers earning more per hour? | `get_causal_estimates` → `driver_earnings_per_hour` | Into zone **+3.38%** [2.93, 3.82]; out of zone **+4.51%** [3.93, 5.04]. |
| Did trips that stay inside the zone get faster? | `get_causal_estimates(flow="within_crz")` → `avg_speed_mph` | +0.54% [−0.42, 1.38], not significant (p = 0.26). The study makes no within-zone claim, since this estimate also fails its placebo test. |

Descriptive questions ("How many trips started in Midtown last month?") go through `query_metrics` and `compare_periods`, which compile governed SQL from `semantic_layer.yml` against the DuckDB marts; run `make agent Q="..."` after `make dbt` to try them.

## Reproduce

> **Data is not committed.** The raw TLC Parquet (~24 GB) and the DuckDB warehouse live in `data/`, which is gitignored. `make download` fetches the public files from the NYC TLC; the aggregated outputs needed to read the results (`reports/`) are included.

```bash
make install                         # Python deps (dbt-duckdb, pyfixest, anthropic, …)
make install-warehouses              # dbt-snowflake, dbt-databricks and their connectors
make download START=2023-01 END=2026-10   # ~24 GB of TLC Parquet into data/raw

# pick a warehouse (credentials from env vars only; see dbt/profiles.yml)
export DBT_TARGET=snowflake          # or databricks, or local
make load                            # Parquet -> raw tables (skipped for local)
make dbt                             # dbt seed + build (55 nodes, incl. 42 data tests) in the warehouse
make export                          # marts -> data/warehouse.duckdb (skipped for local)
make analysis                        # all causal estimates, figures, results.json (~40 min, cached)
make dashboard                       # CSV extracts for the dashboard
make test                            # pytest
```

Airflow: `export AIRFLOW_HOME=$PWD/airflow DBT_TARGET=snowflake && airflow dags test tlc_congestion_pricing 2026-12-15`. The DAG runs download → check → load_to_warehouse → dbt seed → dbt build → (docs, export_marts → analysis → dashboard extracts).

Environment variables (template in [`.env.example`](.env.example); credentials are read from the environment only and never committed): `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PASSWORD`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`; `DATABRICKS_HOST`, `DATABRICKS_HTTP_PATH`, `DATABRICKS_TOKEN`, `DATABRICKS_CATALOG` (default `workspace`).

## Limitations

* Speed is distance ÷ duration from trip records, not GPS, so it includes route choice.
* The yellow-taxi control group is thin (most yellow trips touch the zone), so yellow-only estimates are noisy. The hourly analysis uses Uber/Lyft only.
* Effects are relative to trips outside the zone. If the toll also sped up outside traffic, the true effect is understated.
* 2026 data runs through October only.

## Resume bullet

> Quantified the causal impact of NYC congestion pricing across **1.09B taxi and Uber/Lyft trips** using imputation difference-in-differences and synthetic control, with an Airflow and dbt pipeline on Snowflake and Databricks, an interactive dashboard and a Claude Q&A agent over the dbt metric layer; found **2.2% faster trips into the zone** (95% CI 1.4–3.0%) and **$9M in lost zone-entry fare revenue** in 2025 against $141M in toll revenue.
