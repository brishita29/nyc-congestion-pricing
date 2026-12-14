"""Shared helpers: warehouse access, panel loading and result containers."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DUCKDB_PATH = os.environ.get("DUCKDB_PATH", str(ROOT / "data" / "warehouse.duckdb"))
REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
RESULTS = REPORTS / "results"

POLICY_START = pd.Timestamp("2025-01-05")
FIRST_POST_WEEK = pd.Timestamp("2025-01-06")
TRANSITION_WEEK = pd.Timestamp("2024-12-30")
# Pre-period used to fit pre-trends and the synthetic control.
PRE_START = pd.Timestamp("2023-01-02")

# A control zone enters the panel only if it has this many qualifying trips in every week
# (keeps noisy, near-empty zones from driving zone-level estimates).
MIN_WEEKLY_TRIPS = 50


def connect(read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(DUCKDB_PATH, read_only=read_only)


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    with connect() as con:
        return con.execute(sql, params or []).df()


def load_panel(
    treated_flow: str = "within_crz",
    period: str = "all",
    service: str | None = None,
    min_weekly_trips: int = MIN_WEEKLY_TRIPS,
) -> pd.DataFrame:
    """Zone x week (x service) panel: one treated trip flow against outside-only trips.

    treated_flow : within_crz | crz_inbound | crz_outbound
    period       : all | peak | overnight (congestion-toll period of the pickup time)

    Drops the transition week, and keeps only units (service x zone x flow) observed in every
    week with at least `min_weekly_trips` trips, so the panel is balanced.
    """
    where = [f"trip_flow in ('{treated_flow}', 'outside_only')", "not is_transition_week"]
    if period != "all":
        where.append(f"toll_period = '{period}'")
    if service:
        where.append(f"service = '{service}'")
    df = query(
        f"""
        select week_start, service, pu_zone_id, trip_flow,
               any_value(pu_zone_name) pu_zone_name, any_value(pu_borough) pu_borough,
               bool_or(is_treated) is_treated, bool_or(is_post_policy) is_post_policy,
               bool_or(is_spillover_ring) is_spillover_ring,
               sum(trips) trips, sum(trip_minutes) trip_minutes, sum(trip_miles) trip_miles,
               sum(passenger_fare) passenger_fare, sum(total_paid) total_paid,
               sum(driver_earnings) driver_earnings, sum(cbd_fee) cbd_fee
        from marts.fct_zone_weekly_panel
        where {' and '.join(where)}
        group by all
        """
    )
    df["week_start"] = pd.to_datetime(df["week_start"])
    df["avg_speed_mph"] = df.trip_miles / (df.trip_minutes / 60)
    df["minutes_per_mile"] = df.trip_minutes / df.trip_miles
    df["avg_trip_minutes"] = df.trip_minutes / df.trips
    df["avg_trip_miles"] = df.trip_miles / df.trips
    df["avg_passenger_fare"] = df.passenger_fare / df.trips
    df["driver_earnings_per_hour"] = df.driver_earnings / (df.trip_minutes / 60)
    df["unit"] = df["service"] + ":" + df["pu_zone_id"].astype(str) + ":" + df["trip_flow"]
    n_weeks = df["week_start"].nunique()
    stats = df.groupby("unit").agg(n=("week_start", "size"), min_trips=("trips", "min"))
    keep = stats[(stats.n == n_weeks) & (stats.min_trips >= min_weekly_trips)].index
    df = df[df.unit.isin(keep)].copy()
    df["treated"] = df.is_treated.astype(int)
    df["post"] = df.is_post_policy.astype(int)
    df["treat_post"] = df.treated * df.post
    df["log_speed"] = np.log(df.avg_speed_mph)
    df["log_min_per_mile"] = np.log(df.minutes_per_mile)
    df["log_trip_minutes"] = np.log(df.avg_trip_minutes)
    df["log_trips"] = np.log(df.trips)
    df["log_fare"] = np.log(df.avg_passenger_fare)
    df["log_fare_revenue"] = np.log(df.passenger_fare)
    df["log_driver_per_hour"] = np.log(df.driver_earnings_per_hour)
    df["log_trip_miles"] = np.log(df.avg_trip_miles)
    df["week_service"] = df.week_start.dt.strftime("%Y-%m-%d") + ":" + df.service
    df["week_of_year"] = df.week_start.dt.isocalendar().week.astype(int).clip(upper=52)
    df["year"] = df.week_start.dt.isocalendar().year.astype(int)
    return df.reset_index(drop=True)


def pct(b: float) -> float:
    """Log-point coefficient -> percent change."""
    return float(np.expm1(b) * 100)


@dataclass
class Estimate:
    name: str
    outcome: str
    coef: float
    se: float
    ci_low: float
    ci_high: float
    pvalue: float
    n_obs: int
    n_treated_units: int
    n_control_units: int
    log_outcome: bool = True
    notes: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def pct(self) -> float:
        return pct(self.coef) if self.log_outcome else float("nan")

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.log_outcome:
            d.update(pct_effect=pct(self.coef), pct_ci_low=pct(self.ci_low), pct_ci_high=pct(self.ci_high))
        return d


def save_json(obj, name: str) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    p = RESULTS / name

    def default(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return float(o)
        if isinstance(o, (pd.Timestamp,)):
            return o.strftime("%Y-%m-%d")
        if hasattr(o, "to_dict"):
            return o.to_dict()
        raise TypeError(type(o))

    p.write_text(json.dumps(obj, indent=2, default=default))
    return p
