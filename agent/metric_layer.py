"""A small, safe query compiler over the dbt metric layer.

Metric definitions are read from the dbt semantic layer YAML
(dbt/models/semantic/semantic_layer.yml), so the agent, the dashboard and the memo all use
the same definitions. Questions become SQL only through this compiler: metric, dimension
and grain names are whitelisted and filter values are bound as parameters, so the LLM never
writes raw SQL against the warehouse.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import duckdb
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
SEMANTIC_YAML = ROOT / "dbt" / "models" / "semantic" / "semantic_layer.yml"
RESULTS_JSON = ROOT / "reports" / "results" / "results.json"
DUCKDB_PATH = os.environ.get("DUCKDB_PATH", str(ROOT / "data" / "warehouse.duckdb"))

DAILY_TABLE = "marts.fct_trips_daily_zone"
HOURLY_TABLE = "marts.fct_trips_hourly_segment"

# Dimensions available on each physical table. The hourly table has no zone-level columns.
DAILY_DIMS = {"service", "provider", "pu_zone_name", "pu_borough", "pu_crz_status", "do_crz_status",
              "trip_flow", "is_weekday", "is_post_policy", "is_peak_toll_period"}
HOURLY_DIMS = {"service", "pu_borough", "pu_crz_status", "do_crz_status", "trip_flow", "is_weekday",
               "is_post_policy", "is_peak_toll_period", "pickup_hour"}
TIME_GRAINS = {"day": "trip_date", "week": "date_trunc('week', trip_date)",
               "month": "date_trunc('month', trip_date)", "quarter": "date_trunc('quarter', trip_date)",
               "year": "date_trunc('year', trip_date)"}


@dataclass(frozen=True)
class Metric:
    name: str
    label: str
    description: str
    sql: str


@lru_cache(maxsize=1)
def load_metrics() -> dict[str, Metric]:
    spec = yaml.safe_load(SEMANTIC_YAML.read_text())
    sm = spec["semantic_models"][0]
    measures = {m["name"]: f"{m['agg']}({m.get('expr', m['name'])})" for m in sm["measures"]}
    simple: dict[str, str] = {}
    out: dict[str, Metric] = {}
    for m in spec["metrics"]:
        tp = m["type_params"]
        if m["type"] == "simple":
            sql = measures[tp["measure"]]
            simple[m["name"]] = sql
        elif m["type"] == "ratio":
            sql = f"({simple[tp['numerator']]}) / nullif({simple[tp['denominator']]}, 0)"
        else:  # pragma: no cover - not used in this project
            continue
        out[m["name"]] = Metric(m["name"], m.get("label", m["name"]), m.get("description", ""), sql)
    return out


def describe() -> dict:
    """Catalogue for the LLM: metrics, dimensions, allowed values."""
    with duckdb.connect(DUCKDB_PATH, read_only=True) as con:
        rng = con.execute(f"select min(trip_date), max(trip_date) from {DAILY_TABLE}").fetchone()
    return {
        "metrics": {k: {"label": v.label, "description": v.description} for k, v in load_metrics().items()},
        "dimensions": {
            "service": ["yellow", "fhvhv"],
            "provider": ["Uber", "Lyft", "Curb", "Creative Mobile", "Myle", "Helix", "Other"],
            "pu_zone_name": "TLC pickup zone name; use find_zones to look one up",
            "pu_borough": ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island", "EWR"],
            "pu_crz_status": ["crz", "boundary", "outside", "airport", "unknown"],
            "do_crz_status": ["crz", "boundary", "outside", "airport", "unknown"],
            "trip_flow": ["within_crz", "crz_inbound", "crz_outbound", "outside_only", "other"],
            "is_weekday": [True, False],
            "is_post_policy": [True, False],
            "is_peak_toll_period": [True, False],
            "pickup_hour": "0-23 (hour-level queries cannot also filter or group by zone or provider)",
        },
        "time_grains": list(TIME_GRAINS),
        "data_range": [str(rng[0]), str(rng[1])],
        "policy_start": "2025-01-05",
    }


def compile_query(
    metrics: list[str],
    group_by: list[str] | None = None,
    filters: dict[str, list] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    time_grain: str | None = None,
) -> tuple[str, list]:
    catalogue = load_metrics()
    group_by = list(group_by or [])
    filters = dict(filters or {})
    unknown = [m for m in metrics if m not in catalogue]
    if unknown or not metrics:
        raise ValueError(f"Unknown metric(s) {unknown}. Choose from {sorted(catalogue)}")
    dims_used = set(group_by) | set(filters)
    if dims_used <= DAILY_DIMS:
        table, allowed = DAILY_TABLE, DAILY_DIMS
    elif dims_used <= HOURLY_DIMS:
        table, allowed = HOURLY_TABLE, HOURLY_DIMS
    else:
        bad = dims_used - (DAILY_DIMS | HOURLY_DIMS)
        if bad:
            raise ValueError(f"Unknown dimension(s) {sorted(bad)}")
        raise ValueError("pickup_hour cannot be combined with pu_zone_name or provider; drop one of them")
    if time_grain and time_grain not in TIME_GRAINS:
        raise ValueError(f"time_grain must be one of {list(TIME_GRAINS)}")

    select, groups, where, params = [], [], [], []
    if time_grain:
        select.append(f"{TIME_GRAINS[time_grain]}::date as period_start")
        groups.append("period_start")
    for d in group_by:
        if d not in allowed:
            raise ValueError(f"Cannot group by {d}")
        select.append(d)
        groups.append(d)
    for m in metrics:
        select.append(f"{catalogue[m].sql} as {m}")
    for d, vals in filters.items():
        if d not in allowed:
            raise ValueError(f"Cannot filter on {d}")
        vals = vals if isinstance(vals, list) else [vals]
        if d == "pu_zone_name":
            # case-insensitive match so 'midtown center' works
            where.append("(" + " or ".join(["lower(pu_zone_name) = lower(?)"] * len(vals)) + ")")
        else:
            where.append(f"{d} in ({', '.join(['?'] * len(vals))})")
        params.extend(vals)
    if start_date:
        where.append("trip_date >= ?::date")
        params.append(start_date)
    if end_date:
        where.append("trip_date <= ?::date")
        params.append(end_date)
    sql = f"select {', '.join(select)} from {table}"
    if where:
        sql += " where " + " and ".join(where)
    if groups:
        sql += " group by " + ", ".join(groups) + " order by " + ", ".join(groups)
    return sql, params


def run_query(**kwargs) -> pd.DataFrame:
    sql, params = compile_query(**kwargs)
    with duckdb.connect(DUCKDB_PATH, read_only=True) as con:
        return con.execute(sql, params).df()


def compare_periods(
    metric: str,
    before: tuple[str, str],
    after: tuple[str, str],
    filters: dict | None = None,
    group_by: list[str] | None = None,
) -> pd.DataFrame:
    """Metric in two date windows and the percent change between them (descriptive)."""
    a = run_query(metrics=[metric], filters=filters, group_by=group_by, start_date=before[0], end_date=before[1])
    b = run_query(metrics=[metric], filters=filters, group_by=group_by, start_date=after[0], end_date=after[1])
    keys = list(group_by or [])
    if keys:
        out = a.merge(b, on=keys, suffixes=("_before", "_after"))
    else:
        out = pd.DataFrame({f"{metric}_before": a[metric], f"{metric}_after": b[metric]})
    out["change_pct"] = (out[f"{metric}_after"] / out[f"{metric}_before"] - 1) * 100
    return out


def find_zones(search: str) -> pd.DataFrame:
    with duckdb.connect(DUCKDB_PATH, read_only=True) as con:
        return con.execute(
            "select zone_id, zone_name, borough, crz_status from marts.dim_zones "
            "where lower(zone_name) like lower(?) or lower(borough) like lower(?) order by zone_name",
            [f"%{search}%", f"%{search}%"],
        ).df()


def causal_estimates(flow: str | None = None) -> dict:
    """The causal (counterfactual-adjusted) effects from the analysis, as opposed to the
    raw before/after changes that compare_periods returns."""
    if not RESULTS_JSON.exists():
        return {"error": "Run `python -m analysis.run_all` first."}
    r = json.loads(RESULTS_JSON.read_text())
    keep = ("pct", "pct_low", "pct_high", "pvalue", "n_treated_units", "n_control_units", "yearly")
    prim = {f: {o: {k: v for k, v in e.items() if k in keep} for o, e in d.items()}
            for f, d in r["primary"].items() if flow in (None, f)}
    return {
        "method": "Imputation difference-in-differences vs. outside-zone trips, adjusting for zone-specific "
                  "seasonality and pre-2025 trend; 95% CIs from a zone-cluster bootstrap. Effects in percent.",
        "primary": prim,
        "toll_period": r["heterogeneity"]["toll_period"],
        "synthetic_control": {f: {k: v for k, v in s.items() if k in ("effect_pct", "effect_pct_placebo_band", "placebo_p_value")}
                              for f, s in r["synthetic_control"].items()},
    }
