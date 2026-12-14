"""Effects by hour of day, by zone and by borough."""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from .common import FIRST_POST_WEEK, PRE_START, TRANSITION_WEEK, query


def by_hour(treated_flow: str = "within_crz", weekday: bool = True, service: str = "fhvhv") -> pd.DataFrame:
    """Hourly effects for one service (default Uber/Lyft). Yellow taxis are left out of the hourly
    view: outside the zone they run mostly in upper Manhattan, so their hourly control series is
    thin and noisy (single hours swing by 10-20%)."""
    out = _by_hour_service(treated_flow, weekday, service)
    out["pct"] = np.expm1(out.coef) * 100
    out["pct_low"] = np.expm1(out.ci_low) * 100
    out["pct_high"] = np.expm1(out.ci_high) * 100
    out["flow"] = treated_flow
    out["service"] = service
    out["day_type"] = "weekday" if weekday else "weekend"
    return out


def _by_hour_service(treated_flow: str, weekday: bool, service: str) -> pd.DataFrame:
    """Effect for each pickup hour, with the same logic as the primary estimator.

    For every hour, build the weekly gap in log speed between the treated flow and
    outside-only trips. Fit week-of-year seasonality and a linear trend on the pre-launch
    weeks only, project that counterfactual gap into the post period, and average the
    difference. The standard error combines the uncertainty of the projected mean
    (Newey-West covariance, 8 lags) with the noise of the post-period mean, inflated for
    first-order autocorrelation.
    """
    df = query(
        f"""
        select date_trunc('week', trip_date)::date as week_start, pickup_hour, trip_flow,
               sum(trip_miles) / (sum(trip_minutes) / 60.0) as mph, sum(trips) trips
        from marts.fct_trips_hourly_segment
        where trip_flow in ('{treated_flow}', 'outside_only') and is_weekday = {str(weekday).lower()}
          and service = '{service}'
        group by all
        """
    )
    df["week_start"] = pd.to_datetime(df.week_start)
    lo, hi = df.week_start.min(), df.week_start.max()
    df = df[(df.week_start > lo) & (df.week_start < hi) & (df.week_start != TRANSITION_WEEK)
            & (df.week_start >= PRE_START)]
    post_trips = df[(df.week_start >= FIRST_POST_WEEK) & (df.trip_flow == treated_flow)].groupby("pickup_hour").trips.sum()
    w = df.pivot_table(index=["pickup_hour", "week_start"], columns="trip_flow", values="mph").dropna()
    w["diff"] = np.log(w[treated_flow]) - np.log(w["outside_only"])
    w = w.reset_index()
    w["post"] = (w.week_start >= FIRST_POST_WEEK).astype(int)
    w["trend"] = (w.week_start - FIRST_POST_WEEK).dt.days / 365.25
    w["woy"] = w.week_start.dt.isocalendar().week.astype(int).clip(upper=52)
    rows = []
    for h, g in w.groupby("pickup_hour"):
        pre, post = g[g.post == 0], g[g.post == 1]
        fit = smf.ols("diff ~ trend + C(woy)", data=pre).fit(cov_type="HAC", cov_kwds={"maxlags": 8})
        X = fit.model.data.orig_exog.columns
        Xp = pd.get_dummies(post.woy.astype("category").cat.set_categories(sorted(pre.woy.unique())), prefix="C(woy)", prefix_sep="[T.").astype(float)
        Xp.columns = [c + "]" for c in Xp.columns]
        Xp = Xp.reindex(columns=X, fill_value=0.0)
        Xp["Intercept"] = 1.0
        Xp["trend"] = post.trend.values
        Xp = Xp[X]
        gap = post["diff"].values - Xp.values @ fit.params.values
        xbar = Xp.values.mean(axis=0)
        var_pred = float(xbar @ fit.cov_params().values @ xbar)
        resid = gap - gap.mean()
        rho = float(np.corrcoef(resid[:-1], resid[1:])[0, 1]) if len(resid) > 2 else 0.0
        rho = min(max(rho, 0.0), 0.9)
        var_mean = resid.var(ddof=1) / len(resid) * (1 + rho) / (1 - rho)
        b, se = float(gap.mean()), float(np.sqrt(var_pred + var_mean))
        rows.append({"hour": int(h), "coef": b, "se": se, "ci_low": b - 1.96 * se, "ci_high": b + 1.96 * se,
                     "pre_mph": float(pre[treated_flow].mean()), "trips": float(post_trips.get(h, 0))})
    return pd.DataFrame(rows)


def by_zone(gaps: pd.DataFrame) -> pd.DataFrame:
    """Trip-weighted post-launch gap (actual - counterfactual) per pickup zone, from the
    primary estimator's imputed counterfactuals. Zone-level numbers are noisier than the
    pooled estimate and are for description, not individual significance claims."""
    z = gaps.groupby("pu_zone_id").apply(
        lambda x: pd.Series({"gap": np.average(x.gap, weights=x.trips), "post_trips": x.trips.sum(),
                             "n_weeks": x.week_start.nunique()}), include_groups=False
    ).reset_index()
    zones = query("select zone_id as pu_zone_id, zone_name, borough, crz_status from marts.dim_zones")
    z = z.merge(zones, on="pu_zone_id")
    z["pct"] = np.expm1(z.gap) * 100
    return z.sort_values("pct", ascending=False)


def by_borough(gaps: pd.DataFrame) -> pd.DataFrame:
    zones = query("select zone_id as pu_zone_id, borough from marts.dim_zones")
    g = gaps.merge(zones, on="pu_zone_id")
    b = g.groupby("borough").apply(
        lambda x: pd.Series({"gap": np.average(x.gap, weights=x.trips), "post_trips": x.trips.sum(),
                             "n_zones": x.pu_zone_id.nunique()}), include_groups=False
    ).reset_index()
    b["pct"] = np.expm1(b.gap) * 100
    return b
