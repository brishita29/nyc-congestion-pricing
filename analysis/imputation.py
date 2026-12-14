"""Primary estimator: imputation DiD with group-specific seasonality and pre-trend.

Why not plain two-way fixed effects?
    The event study on the raw TWFE model shows two problems in the pre-period:
      1. Strong relative seasonality: CRZ trips are relatively slower every Sept-Dec
         (holiday traffic in Midtown), so the choice of reference month moves the estimate.
      2. A pre-existing trend: CRZ trip volumes were already shrinking relative to the outer
         boroughs by ~8% a year in 2023-24, and relative speeds drifted by ~-1.5% a year.
    A plain post dummy would book those patterns as policy effects.

Estimator (Borusyak, Jaravel & Spiess 2024 imputation, extended with group trends):
    1. Fit on untreated observations only (all control weeks + treated weeks before launch):
           y_ust = a_us + g_ts + s_{woy} * CRZ_u + d * CRZ_u * t + e
       unit FE, week-by-service FE, CRZ-specific week-of-year seasonality, and a CRZ-specific
       linear trend.
    2. Predict the untreated counterfactual for every treated post-launch observation.
    3. The effect is the trip-weighted average of (actual - counterfactual).
    Inference: cluster bootstrap over pickup zones (the unit of treatment assignment).
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pyfixest as pf

from .common import FIRST_POST_WEEK

warnings.filterwarnings("ignore", category=UserWarning)


def _prep(df: pd.DataFrame, post_start: pd.Timestamp) -> pd.DataFrame:
    d = df.copy()
    d["post"] = (d.week_start >= post_start).astype(int)
    d["treat_post"] = d.treated * d.post
    d["trend"] = (d.week_start - pd.Timestamp("2025-01-06")).dt.days / 365.25
    d["treated_trend"] = d.treated * d.trend
    d["seas"] = np.where(d.treated == 1, d.week_of_year, 0)
    return d


def _fit_predict(d: pd.DataFrame, outcome: str, seasonal: bool, trend: bool, covariates: str = "") -> np.ndarray:
    fe = "unit + week_service" + (" + seas" if seasonal else "")
    terms = (["treated_trend"] if trend else []) + ([covariates] if covariates else [])
    rhs = " + ".join(terms) or "1"
    train = d[d.treat_post == 0]
    fit = pf.feols(f"{outcome} ~ {rhs} | {fe}", data=train, weights="trips")
    test = d[d.treat_post == 1]
    return test[outcome].to_numpy() - np.asarray(fit.predict(newdata=test))


def att(
    df: pd.DataFrame,
    outcome: str = "log_speed",
    seasonal: bool = True,
    trend: bool = True,
    post_start: pd.Timestamp = FIRST_POST_WEEK,
    post_end: pd.Timestamp | None = None,
    n_boot: int = 199,
    seed: int = 11,
    covariates: str = "",
) -> dict:
    """Average treatment effect on the treated (log points), its monthly path, and a
    zone-cluster bootstrap 95% CI for both."""
    d = _prep(df, post_start)
    if post_end is not None:
        d = d[d.week_start < post_end]
    tp = d[d.treat_post == 1]
    gaps = _fit_predict(d, outcome, seasonal, trend, covariates)
    w = tp.trips.to_numpy()
    months = tp.week_start.dt.strftime("%Y-%m").to_numpy()
    years = tp.week_start.dt.year.to_numpy()

    def summarise(g, w, months, years):
        overall = np.average(g, weights=w)
        by_m = pd.Series(g * w).groupby(months).sum() / pd.Series(w).groupby(months).sum()
        by_y = pd.Series(g * w).groupby(years).sum() / pd.Series(w).groupby(years).sum()
        return overall, by_m, by_y

    est, by_month, by_year = summarise(gaps, w, months, years)

    rng = np.random.default_rng(seed)
    zones = d.pu_zone_id.unique()
    by_zone = {z: g for z, g in d.groupby("pu_zone_id")}
    boot, boot_m, boot_y = [], [], []
    for b in range(n_boot):
        pick = rng.choice(zones, size=len(zones), replace=True)
        db = pd.concat([by_zone[z].assign(unit=by_zone[z].unit + f"#{k}") for k, z in enumerate(pick)],
                       ignore_index=True)
        if db.treat_post.sum() == 0 or (db.treated == 0).sum() == 0:
            continue
        try:
            g = _fit_predict(db, outcome, seasonal, trend, covariates)
        except Exception:
            continue
        tpb = db[db.treat_post == 1]
        o, m, y = summarise(g, tpb.trips.to_numpy(), tpb.week_start.dt.strftime("%Y-%m").to_numpy(),
                            tpb.week_start.dt.year.to_numpy())
        boot.append(o)
        boot_m.append(m)
        boot_y.append(y)
    boot = np.array(boot)
    bm = pd.concat(boot_m, axis=1)
    by = pd.concat(boot_y, axis=1)
    se = float(boot.std(ddof=1))
    path = pd.DataFrame({
        "month": by_month.index,
        "coef": by_month.values,
        "ci_low": bm.quantile(0.025, axis=1).reindex(by_month.index).values,
        "ci_high": bm.quantile(0.975, axis=1).reindex(by_month.index).values,
    })
    yearly = pd.DataFrame({
        "year": by_year.index.astype(int),
        "coef": by_year.values,
        "ci_low": by.quantile(0.025, axis=1).reindex(by_year.index).values,
        "ci_high": by.quantile(0.975, axis=1).reindex(by_year.index).values,
    })
    return {
        "coef": float(est),
        "se": se,
        "ci_low": float(np.quantile(boot, 0.025)),
        "ci_high": float(np.quantile(boot, 0.975)),
        "pvalue": float(min(1.0, 2 * min((boot <= 0).mean(), (boot >= 0).mean()))),
        "n_boot": int(len(boot)),
        "n_treated_obs": int(len(tp)),
        "n_treated_units": int(d.loc[d.treated == 1, "unit"].nunique()),
        "n_control_units": int(d.loc[d.treated == 0, "unit"].nunique()),
        "monthly": path,
        "yearly": yearly,
        "gaps": pd.DataFrame({"week_start": tp.week_start.values, "unit": tp.unit.values,
                              "pu_zone_id": tp.pu_zone_id.values, "gap": gaps, "trips": w}),
    }


def pre_period_fit(df: pd.DataFrame, outcome: str = "log_speed", seasonal: bool = True, trend: bool = True) -> pd.DataFrame:
    """Monthly in-sample residual gaps for treated units before launch (should hover near 0)."""
    d = _prep(df, FIRST_POST_WEEK)
    fe = "unit + week_service" + (" + seas" if seasonal else "")
    rhs = "treated_trend" if trend else "1"
    train = d[d.treat_post == 0]
    fit = pf.feols(f"{outcome} ~ {rhs} | {fe}", data=train, weights="trips")
    t = train[train.treated == 1].copy()
    t["gap"] = t[outcome].to_numpy() - np.asarray(fit.predict(newdata=t))
    t["month"] = t.week_start.dt.strftime("%Y-%m")
    g = t.groupby("month").apply(lambda x: np.average(x.gap, weights=x.trips), include_groups=False)
    return g.rename("coef").reset_index()
