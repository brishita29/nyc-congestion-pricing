"""Difference-in-differences and event-study models.

Design
------
Unit      : pickup zone x service (yellow taxi, HVFHV), weekly.
Treated   : trips that start and end inside the Congestion Relief Zone (CRZ).
Control   : trips that start and end outside it (airports, boundary zones excluded).
Treatment : weeks from Monday 6 Jan 2025 on (tolling began Sunday 5 Jan 2025).

Main specification (two-way fixed effects):
    y_ust = a_us + g_ts + b * (CRZ_u x Post_t) + e_ust
where a_us are unit fixed effects and g_ts are week-by-service fixed effects, so each
service is compared with itself in the same week. Observations are weighted by trips;
standard errors are clustered by pickup zone (the level at which treatment is assigned).
With a single adoption date, TWFE has none of the staggered-timing problems.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pyfixest as pf

from .common import FIRST_POST_WEEK, Estimate

OUTCOMES = {
    "log_speed": "Average trip speed (mph)",
    "log_min_per_mile": "Minutes per mile",
    "log_trip_minutes": "Average trip time (minutes)",
    "log_trip_miles": "Average trip distance (miles)",
    "log_trips": "Trips per zone-week",
    "log_fare": "Average base fare (USD)",
    "log_fare_revenue": "Fare revenue per zone-week (USD)",
    "log_driver_per_hour": "Driver earnings per engaged hour (USD)",
}


def did(
    df: pd.DataFrame,
    outcome: str = "log_speed",
    name: str = "main",
    fe: str = "unit + week_service",
    weights: str | None = "trips",
    covariates: str = "",
    notes: str = "",
) -> Estimate:
    rhs = "treat_post" + (f" + {covariates}" if covariates else "")
    fit = pf.feols(f"{outcome} ~ {rhs} | {fe}", data=df, weights=weights, vcov={"CRV1": "pu_zone_id"})
    tidy = fit.tidy().loc["treat_post"]
    return Estimate(
        name=name,
        outcome=outcome,
        coef=float(tidy["Estimate"]),
        se=float(tidy["Std. Error"]),
        ci_low=float(tidy["2.5%"]),
        ci_high=float(tidy["97.5%"]),
        pvalue=float(tidy["Pr(>|t|)"]),
        n_obs=int(fit._N),
        n_treated_units=int(df.loc[df.treated == 1, "unit"].nunique()),
        n_control_units=int(df.loc[df.treated == 0, "unit"].nunique()),
        log_outcome=outcome.startswith("log_"),
        notes=notes,
    )


def event_study(df: pd.DataFrame, outcome: str = "log_speed", weights: str | None = "trips") -> pd.DataFrame:
    """Treated x month-relative-to-launch coefficients (reference: December 2024).

    Weekly observations, unit and week-by-service fixed effects, zone-clustered errors.
    """
    d = df.copy()
    m = d.week_start.dt.year * 12 + d.week_start.dt.month
    d["rel_month"] = (m - (2025 * 12 + 1)).astype(int)
    fit = pf.feols(
        f"{outcome} ~ i(rel_month, treated, ref=-1) | unit + week_service",
        data=d, weights=weights, vcov={"CRV1": "pu_zone_id"},
    )
    t = fit.tidy().reset_index()
    t = t[t["Coefficient"].str.contains("rel_month")].copy()
    t["rel_month"] = t["Coefficient"].str.extract(r"rel_month::(-?\d+)").astype(int)
    out = t.rename(columns={"Estimate": "coef", "Std. Error": "se", "2.5%": "ci_low", "97.5%": "ci_high", "Pr(>|t|)": "pvalue"})
    out = out[["rel_month", "coef", "se", "ci_low", "ci_high", "pvalue"]]
    out = pd.concat([out, pd.DataFrame([{"rel_month": -1, "coef": 0.0, "se": 0.0, "ci_low": 0.0, "ci_high": 0.0, "pvalue": np.nan}])])
    out = out.sort_values("rel_month").reset_index(drop=True)
    out["month"] = [(pd.Timestamp("2025-01-01") + pd.DateOffset(months=int(r))).strftime("%Y-%m") for r in out.rel_month]
    return out


def pretrend_test(es: pd.DataFrame, df: pd.DataFrame, outcome: str = "log_speed") -> dict:
    """Joint Wald test that all pre-period event-study coefficients are zero, plus a linear
    pre-trend slope test (treated x time trend on pre-period data only)."""
    d = df[df.week_start < FIRST_POST_WEEK].copy()
    d["trend"] = (d.week_start - d.week_start.min()).dt.days / 365.25
    d["treated_trend"] = d.treated * d.trend
    fit = pf.feols(f"{outcome} ~ treated_trend | unit + week_service", data=d, weights="trips", vcov={"CRV1": "pu_zone_id"})
    t = fit.tidy().loc["treated_trend"]
    pre = es[(es.rel_month < -1)]
    # Wald on pre coefficients assuming independence across months (conservative summary).
    chi2 = float(((pre.coef / pre.se) ** 2).sum())
    from scipy import stats

    return {
        "pre_trend_slope_per_year": float(t["Estimate"]),
        "pre_trend_slope_se": float(t["Std. Error"]),
        "pre_trend_slope_p": float(t["Pr(>|t|)"]),
        "pre_coef_wald_chi2": chi2,
        "pre_coef_wald_df": int(len(pre)),
        "pre_coef_wald_p": float(1 - stats.chi2.cdf(chi2, len(pre))),
        "pre_coef_share_ci_covers_zero": float(((pre.ci_low <= 0) & (pre.ci_high >= 0)).mean()),
    }


def randomization_inference(df: pd.DataFrame, outcome: str = "log_speed", n_perm: int = 500, seed: int = 7) -> dict:
    """Permutation test: reassign 'treated' to random sets of zones (same count as the CRZ),
    re-estimate the unweighted DiD, and see how extreme the real estimate is.

    Uses the two-way within transformation, which is exact for a balanced panel.
    """
    rng = np.random.default_rng(seed)
    d = df[["unit", "pu_zone_id", "service", "week_start", "post", "treated", outcome]].copy()
    # Two-way demean y within service (unit and week effects).
    d["y"] = d[outcome] - d.groupby("unit")[outcome].transform("mean")
    d["y"] = d["y"] - d.groupby(["service", "week_start"])["y"].transform("mean")
    zones = d.pu_zone_id.unique()
    treated_zones = d.loc[d.treated == 1, "pu_zone_id"].unique()

    def estimate(tz: np.ndarray) -> float:
        D = (d.pu_zone_id.isin(tz) & (d.post == 1)).astype(float)
        D = D - D.groupby(d.unit).transform("mean")
        D = D - D.groupby([d.service, d.week_start]).transform("mean")
        return float((D * d.y).sum() / (D * D).sum())

    actual = estimate(treated_zones)
    perms = np.array([estimate(rng.choice(zones, size=len(treated_zones), replace=False)) for _ in range(n_perm)])
    return {
        "actual_coef": actual,
        "n_perm": n_perm,
        "perm_p_two_sided": float((np.abs(perms) >= abs(actual)).mean()),
        "perm_quantiles": {q: float(np.quantile(perms, q)) for q in (0.025, 0.5, 0.975)},
        "perm_draws": perms.tolist(),
    }
