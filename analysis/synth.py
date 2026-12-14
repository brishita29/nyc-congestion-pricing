"""Synthetic control check.

Treated series : weekly log speed of one treated trip flow - trips within the CRZ, or trips
                 into it - both services pooled (ratio of total miles to total hours).
Donor pool     : outside-zone pickup zones (outside-only trips, both services pooled).
Estimator      : de-meaned synthetic control (Doudchenko & Imbens 2016; Ferman & Pinto 2021).
                 Non-negative weights summing to one are fit to the pre-period *deviations
                 from each series' own pre-period mean*. A level shift is allowed because the
                 CRZ is slower than every donor, so no convex combination can match its level.
Inference      : in-space placebos. Each donor in turn is treated as if it were the CRZ; the
                 p-value is the rank of the CRZ's post/pre RMSPE ratio among all placebos.
Validation     : the weights are also fit on 2023 only and checked against 2024, a year with no
                 policy, to show the method tracks the CRZ out of sample.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import nnls

from .common import FIRST_POST_WEEK, PRE_START, TRANSITION_WEEK, query

MIN_DONOR_WEEKLY_TRIPS = 200


def load_series(treated_flow: str = "within_crz") -> tuple[pd.Series, pd.DataFrame]:
    df = query(
        f"""
        select week_start, pu_zone_id, is_treated,
               sum(trips) as trips, sum(trip_miles) as miles, sum(trip_minutes) / 60.0 as hours
        from marts.fct_zone_weekly_panel
        where trip_flow in ('{treated_flow}', 'outside_only')
        group by all
        """
    )
    df["week_start"] = pd.to_datetime(df.week_start)
    df = df[(df.week_start >= PRE_START) & (df.week_start != TRANSITION_WEEK)]
    t = df[df.is_treated].groupby("week_start")[["miles", "hours"]].sum()
    treated = np.log(t.miles / t.hours).rename("crz")
    c = df[~df.is_treated]
    n_weeks = treated.index.nunique()
    ok = c.groupby("pu_zone_id").agg(n=("week_start", "nunique"), mn=("trips", "min"))
    ok = ok[(ok.n == n_weeks) & (ok.mn >= MIN_DONOR_WEEKLY_TRIPS)].index
    c = c[c.pu_zone_id.isin(ok)]
    donors = np.log(c.pivot(index="week_start", columns="pu_zone_id", values="miles")
                    / c.pivot(index="week_start", columns="pu_zone_id", values="hours"))
    donors = donors.loc[treated.index]
    return treated, donors


def fit_weights(y_pre: np.ndarray, X_pre: np.ndarray, penalty: float = 1e4) -> np.ndarray:
    """Non-negative weights summing to one, minimising pre-period squared error (demeaned)."""
    yd = y_pre - y_pre.mean()
    Xd = X_pre - X_pre.mean(axis=0)
    A = np.vstack([Xd, penalty * np.ones((1, X_pre.shape[1]))])
    b = np.concatenate([yd, [penalty]])
    w, _ = nnls(A, b, maxiter=10_000)
    return w / w.sum()


def synth_path(y: pd.Series, X: pd.DataFrame, pre_mask: np.ndarray) -> tuple[pd.Series, np.ndarray]:
    w = fit_weights(y.values[pre_mask], X.values[pre_mask])
    synth = X.values @ w
    # Allow the level shift: align on the pre-period mean.
    synth = synth - synth[pre_mask].mean() + y.values[pre_mask].mean()
    return pd.Series(synth, index=y.index), w


def rmspe(gap: np.ndarray) -> float:
    return float(np.sqrt(np.mean(gap ** 2)))


def run(treated_flow: str = "within_crz") -> dict:
    y, X = load_series(treated_flow)
    pre = (y.index < FIRST_POST_WEEK)
    post = ~pre
    synth, w = synth_path(y, X, pre)
    gap = y - synth
    effect_log = float(gap[post].mean())

    # Out-of-sample validation: fit on 2023, evaluate on 2024 (no policy in either year).
    fit23 = (y.index < pd.Timestamp("2024-01-01"))
    val24 = (~fit23) & pre
    s_val, _ = synth_path(y[fit23 | val24], X[fit23 | val24], fit23[fit23 | val24])
    val_gap = (y[fit23 | val24] - s_val)[val24[fit23 | val24]]

    # In-space placebos.
    ratios = {}
    for j in X.columns:
        yj = X[j]
        Xj = X.drop(columns=j)
        sj, _ = synth_path(yj, Xj, pre)
        g = (yj - sj).values
        ratios[int(j)] = rmspe(g[post]) / rmspe(g[pre])
    crz_ratio = rmspe(gap.values[post]) / rmspe(gap.values[pre])
    all_ratios = np.array(list(ratios.values()) + [crz_ratio])
    p = float((all_ratios >= crz_ratio).mean())

    # Placebo effect distribution (mean post gap) for a CI-like band.
    placebo_effects = []
    for j in X.columns:
        sj, _ = synth_path(X[j], X.drop(columns=j), pre)
        placebo_effects.append(float((X[j] - sj)[post].mean()))
    placebo_effects = np.array(placebo_effects)
    lo, hi = np.quantile(placebo_effects, [0.025, 0.975])

    weights = (pd.Series(w, index=X.columns).sort_values(ascending=False))
    zones = query("select zone_id, zone_name, borough from marts.dim_zones").set_index("zone_id")
    top = [
        {"zone_id": int(z), "zone_name": zones.loc[z, "zone_name"], "borough": zones.loc[z, "borough"], "weight": float(v)}
        for z, v in weights[weights > 0.01].items()
    ]
    series = pd.DataFrame({"week_start": y.index.strftime("%Y-%m-%d"), "crz_log_speed": y.values,
                           "synthetic_log_speed": synth.values, "crz_mph": np.exp(y.values),
                           "synthetic_mph": np.exp(synth.values)})
    return {
        "effect_log_points": effect_log,
        "effect_pct": float(np.expm1(effect_log) * 100),
        # Placebo-based 95% band: CRZ effect minus the placebo distribution's 2.5/97.5 quantiles.
        "effect_pct_placebo_band": [float(np.expm1(effect_log - hi) * 100), float(np.expm1(effect_log - lo) * 100)],
        "pre_rmspe": rmspe(gap.values[pre]),
        "post_rmspe": rmspe(gap.values[post]),
        "rmspe_ratio": crz_ratio,
        "placebo_p_value": p,
        "n_donors": int(X.shape[1]),
        "n_pre_weeks": int(pre.sum()),
        "n_post_weeks": int(post.sum()),
        "validation_2024_mean_gap_pct": float(np.expm1(val_gap.mean()) * 100),
        "validation_2024_rmspe": rmspe(val_gap.values),
        "top_donor_weights": top,
        "placebo_effects_pct": (np.expm1(placebo_effects) * 100).tolist(),
        "series": series.to_dict(orient="records"),
    }
