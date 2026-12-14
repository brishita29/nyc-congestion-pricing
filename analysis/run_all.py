"""Run the full causal analysis and write results for the memo, dashboard and agent.

    python -m analysis.run_all            # full run (~15 min on 4 cores)
    python -m analysis.run_all --quick    # fewer bootstrap draws, for development

Outputs
    reports/results/*.json     every estimate, with CIs
    reports/extracts/*.csv     Tableau / Power BI-ready extracts
    reports/figures/*.png      static charts for the README and memo
"""
from __future__ import annotations

import argparse
import json
import time
import warnings

import numpy as np
import pandas as pd

from . import did as did_mod
from . import figures
from . import heterogeneity as het
from . import synth
from .common import REPORTS, FIRST_POST_WEEK, Estimate, load_panel, pct, query, save_json
from .imputation import att as _att, pre_period_fit

import hashlib
import pickle

CACHE = REPORTS / "cache"


def cached(key: str, fn):
    """Checkpoint expensive steps so an interrupted run resumes where it stopped."""
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / (hashlib.md5(key.encode()).hexdigest() + ".pkl")
    if p.exists():
        return pickle.loads(p.read_bytes())
    out = fn()
    p.write_bytes(pickle.dumps(out))
    return out


def att(df, outcome="log_speed", *, tag: str = "", **kw):
    key = f"att|{tag}|{outcome}|{sorted((k, str(v)) for k, v in kw.items())}|{len(df)}"
    return cached(key, lambda: _att(df, outcome, **kw))

warnings.filterwarnings("ignore")
EXTRACTS = REPORTS / "extracts"

FLOWS = {
    "within_crz": "Trips within the zone",
    "crz_inbound": "Trips into the zone",
    "crz_outbound": "Trips out of the zone",
}
OUTCOMES = {
    "log_speed": "Average speed",
    "log_trip_minutes": "Average trip time",
    "log_min_per_mile": "Minutes per mile",
    "log_trip_miles": "Average trip distance",
    "log_trips": "Trip volume",
    "log_fare": "Average base fare",
    "log_fare_revenue": "Fare revenue",
    "log_driver_per_hour": "Driver earnings per engaged hour",
}


def log(msg: str, t0: float) -> None:
    print(f"[{time.time() - t0:6.0f}s] {msg}", flush=True)


def fmt(r: dict) -> dict:
    """Add percent versions of a log-point estimate."""
    return {**{k: v for k, v in r.items() if k not in ("monthly", "yearly", "gaps")},
            "pct": pct(r["coef"]), "pct_low": pct(r["ci_low"]), "pct_high": pct(r["ci_high"])}


def descriptives() -> dict:
    tot = query("""
        select service, sum(raw_trips) raw, sum(valid_trips) valid,
               min(source_month) first_month, max(source_month) last_month
        from marts.fct_data_quality_monthly group by 1""")
    yearly = query("""
        select year(trip_date) yr, trip_flow, service,
               sum(trips) trips, sum(trip_miles) / (sum(trip_minutes) / 60) mph,
               sum(trip_minutes) / sum(trips) avg_minutes, sum(passenger_fare) fare_revenue,
               sum(cbd_fee) cbd_fee, sum(driver_earnings) driver_earnings
        from marts.fct_trips_daily_zone group by all order by all""")
    fee = query("""
        select year(trip_date) yr, service, sum(cbd_fee) cbd_fee, sum(trips_with_cbd_fee) charged_trips
        from marts.fct_trips_daily_zone where trip_date >= '2025-01-05' group by all order by all""")
    return {
        "totals": tot.to_dict(orient="records"),
        "raw_trips_total": int(tot.raw.sum()),
        "valid_trips_total": int(tot.valid.sum()),
        "yearly": yearly.to_dict(orient="records"),
        "cbd_fee_collected_on_tlc_trips": fee.to_dict(orient="records"),
    }


def dollar_impact(r: dict, panel: pd.DataFrame, value_col: str) -> dict:
    """Convert a log-revenue ATT into dollars: sum over treated post weeks of
    actual - actual / exp(gap); the interval scales each year's actual by its yearly ATT bounds."""
    g = r["gaps"].merge(panel[["unit", "week_start", value_col]], on=["unit", "week_start"])
    g["cf"] = g[value_col] / np.exp(g.gap)
    g["year"] = pd.to_datetime(g.week_start).dt.year
    actual = g.groupby("year")[value_col].sum()
    yearly = r["yearly"].set_index("year")
    out = {}
    for y, a in actual.items():
        out[int(y)] = {
            "actual": float(a),
            "impact": float((g.loc[g.year == y, value_col] - g.loc[g.year == y, "cf"]).sum()),
            # Bounds from that year's bootstrap interval of the average effect.
            "impact_low": float(a * (1 - np.exp(-yearly.loc[y, "ci_low"]))),
            "impact_high": float(a * (1 - np.exp(-yearly.loc[y, "ci_high"]))),
            "weeks": int(g.loc[g.year == y, "week_start"].nunique()),
        }
    return out


def main(quick: bool = False) -> None:
    t0 = time.time()
    nb_main = 49 if quick else 199
    nb_other = 29 if quick else 49
    EXTRACTS.mkdir(parents=True, exist_ok=True)
    results: dict = {"generated_at": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M UTC"),
                     "policy_start": "2025-01-05", "bootstrap_draws_main": nb_main}

    results["descriptives"] = descriptives()
    log("descriptives", t0)

    panels = {f: load_panel(f) for f in FLOWS}
    results["panel"] = {f: {"rows": len(p), "treated_units": int(p[p.treated == 1].unit.nunique()),
                            "control_units": int(p[p.treated == 0].unit.nunique()),
                            "weeks": int(p.week_start.nunique()),
                            "first_week": p.week_start.min().strftime("%Y-%m-%d"),
                            "last_week": p.week_start.max().strftime("%Y-%m-%d")} for f, p in panels.items()}

    # 1. Primary estimates: imputation DiD with CRZ seasonality + pre-trend --------------------
    primary, paths, zone_gaps = {}, {}, {}
    for f, p in panels.items():
        primary[f] = {}
        for o in OUTCOMES:
            r = att(p, o, tag=f, n_boot=nb_main if o == "log_speed" else nb_other)
            primary[f][o] = fmt(r) | {"yearly": r["yearly"].to_dict(orient="records")}
            if o == "log_speed":
                paths[f] = r["monthly"]
                zone_gaps[f] = r["gaps"]
            if o == "log_fare_revenue":
                primary[f][o]["dollars"] = dollar_impact(r, p, "passenger_fare")
            if o == "log_trips":
                g = r["gaps"].merge(p[["unit", "week_start", "trips"]].rename(columns={"trips": "n"}), on=["unit", "week_start"])
                primary[f][o]["trips_impact_total"] = float((g.n - g.n / np.exp(g.gap)).sum())
        log(f"primary estimates: {f}", t0)
    results["primary"] = primary

    # Event-study style path (monthly effects) + pre-period fit residuals
    es = {}
    for f, p in panels.items():
        pre = pre_period_fit(p, "log_speed")
        post = paths[f]
        es[f] = pd.concat([pre.assign(ci_low=np.nan, ci_high=np.nan, period="pre"), post.assign(period="post")])
        es[f]["pct"] = np.expm1(es[f].coef) * 100
        es[f]["pct_low"] = np.expm1(es[f].ci_low) * 100
        es[f]["pct_high"] = np.expm1(es[f].ci_high) * 100
    results["event_study_imputation"] = {f: v.to_dict(orient="records") for f, v in es.items()}

    # Naive TWFE event study (no seasonality/trend adjustment) - shown to justify the design
    naive_es = {f: did_mod.event_study(panels[f], "log_speed") for f in ("within_crz", "crz_inbound")}
    results["event_study_twfe_naive"] = {f: v.to_dict(orient="records") for f, v in naive_es.items()}
    results["pretrend_tests_twfe"] = {f: did_mod.pretrend_test(naive_es[f], panels[f]) for f in naive_es}
    log("event studies", t0)

    # 2. Heterogeneity ------------------------------------------------------------------------
    period = {}
    for f in ("within_crz", "crz_inbound", "crz_outbound"):
        for per in ("peak", "overnight"):
            period[f"{f}|{per}"] = fmt(att(load_panel(f, per), "log_speed", tag=f"{f}|{per}", n_boot=nb_other))
    services = {}
    for f in ("within_crz", "crz_inbound"):
        for s in ("yellow", "fhvhv"):
            services[f"{f}|{s}"] = fmt(att(load_panel(f, service=s), "log_speed", tag=f"{f}|{s}", n_boot=nb_other))
    hours = pd.concat([het.by_hour(f, wd) for f in ("within_crz", "crz_inbound") for wd in (True, False)])
    zones = pd.concat([het.by_zone(zone_gaps[f]).assign(flow=f) for f in FLOWS])
    boroughs = het.by_borough(zone_gaps["crz_inbound"]).assign(flow="crz_inbound")
    results["heterogeneity"] = {"toll_period": period, "service": services,
                                "by_borough_inbound": boroughs.to_dict(orient="records")}
    hours.to_csv(EXTRACTS / "effect_by_hour.csv", index=False)
    zones.to_csv(EXTRACTS / "effect_by_zone.csv", index=False)
    boroughs.to_csv(EXTRACTS / "effect_by_borough.csv", index=False)
    results["by_hour"] = hours.to_dict(orient="records")
    results["by_zone"] = zones.to_dict(orient="records")
    log("heterogeneity", t0)

    # 3. Robustness ---------------------------------------------------------------------------
    rob = []
    for f in ("within_crz", "crz_inbound"):
        p = panels[f]
        e = did_mod.did(p, "log_speed")
        rob.append({"flow": f, "spec": "Two-way FE DiD, no seasonality or trend (naive)", "coef": e.coef,
                    "ci_low": e.ci_low, "ci_high": e.ci_high, "pvalue": e.pvalue})
        e = did_mod.did(p, "log_speed", fe="unit + week_service + treated^week_of_year")
        rob.append({"flow": f, "spec": "Two-way FE DiD + CRZ seasonality", "coef": e.coef,
                    "ci_low": e.ci_low, "ci_high": e.ci_high, "pvalue": e.pvalue})
        e = did_mod.did(p, "log_speed", weights=None, fe="unit + week_service + treated^week_of_year")
        rob.append({"flow": f, "spec": "Same, unweighted", "coef": e.coef,
                    "ci_low": e.ci_low, "ci_high": e.ci_high, "pvalue": e.pvalue})
        runs = [
            ("Primary: imputation DiD, CRZ seasonality + pre-trend", p, {}),
            ("Seasonality only (no pre-trend)", p, {"trend": False}),
            ("Controls exclude the 60th-110th St spillover ring", p[(p.treated == 1) | (~p.is_spillover_ring)], {}),
            ("Controls outside Manhattan only", p[(p.treated == 1) | (p.pu_borough != "Manhattan")], {}),
            ("Adjusting for average trip distance", p, {"covariates": "log_trip_miles"}),
            ("Post window 2025 only", p, {"post_end": pd.Timestamp("2026-01-01")}),
        ]
        for name, data, kw in runs:
            r = att(data, "log_speed", tag=f"rob|{f}|{name}", n_boot=nb_other, **kw)
            rob.append({"flow": f, "spec": name, "coef": r["coef"], "ci_low": r["ci_low"],
                        "ci_high": r["ci_high"], "pvalue": r["pvalue"]})
        # Uber/Lyft only: the yellow-taxi comparison group outside the zone is small (~29 zones,
        # mostly the upper-Manhattan ring), so the HVFHV-only estimate is the cleaner comparison.
        pf_ = load_panel(f, service="fhvhv")
        for name, data, kw in [
            ("Uber/Lyft trips only", pf_, {}),
            ("Uber/Lyft only, controls exclude spillover ring", pf_[(pf_.treated == 1) | (~pf_.is_spillover_ring)], {}),
            ("Uber/Lyft only placebo: fake launch 1 Jul 2024", pf_[pf_.week_start < pd.Timestamp("2024-12-30")],
             {"post_start": pd.Timestamp("2024-07-01")}),
        ]:
            r = att(data, "log_speed", tag=f"rob|{f}|{name}", n_boot=nb_other, **kw)
            rob.append({"flow": f, "spec": name, "coef": r["coef"], "ci_low": r["ci_low"],
                        "ci_high": r["ci_high"], "pvalue": r["pvalue"]})
        # Placebo: pretend the policy started 1 July 2024, using only pre-policy data.
        pp = p[p.week_start < pd.Timestamp("2024-12-30")]
        r = att(pp, "log_speed", tag=f"placebo|{f}", post_start=pd.Timestamp("2024-07-01"), n_boot=nb_other)
        rob.append({"flow": f, "spec": "Placebo: fake launch 1 Jul 2024 (pre-policy data only)", "coef": r["coef"],
                    "ci_low": r["ci_low"], "ci_high": r["ci_high"], "pvalue": r["pvalue"]})
        log(f"robustness: {f}", t0)
    rob = pd.DataFrame(rob)
    rob["pct"] = np.expm1(rob.coef) * 100
    rob["pct_low"] = np.expm1(rob.ci_low) * 100
    rob["pct_high"] = np.expm1(rob.ci_high) * 100
    results["robustness"] = rob.to_dict(orient="records")
    rob.to_csv(EXTRACTS / "robustness.csv", index=False)

    ri = {f: cached(f"ri|{f}|{quick}", lambda f=f: did_mod.randomization_inference(
        panels[f], "log_speed", n_perm=200 if quick else 1000)) for f in ("within_crz", "crz_inbound")}
    results["randomization_inference"] = {f: {k: v for k, v in r.items() if k != "perm_draws"} for f, r in ri.items()}
    results["randomization_draws"] = {f: r["perm_draws"] for f, r in ri.items()}
    log("randomization inference", t0)

    # 4. Synthetic control --------------------------------------------------------------------
    results["synthetic_control"] = {
        f: cached(f"synth|{f}", lambda f=f: synth.run(f)) for f in ("within_crz", "crz_inbound")
    }
    log("synthetic control", t0)

    # 5. Extracts for BI tools --------------------------------------------------------------
    query("""
        select trip_date, service, pu_zone_id, pu_zone_name, pu_borough, pu_crz_status, do_crz_status,
               trip_flow, is_peak_toll_period, is_weekday, is_post_policy,
               sum(trips) trips, sum(trip_minutes) trip_minutes, sum(trip_miles) trip_miles,
               sum(passenger_fare) passenger_fare, sum(total_paid) total_paid, sum(cbd_fee) cbd_fee,
               sum(driver_earnings) driver_earnings
        from marts.fct_trips_daily_zone group by all
    """).to_parquet(EXTRACTS / "trips_daily_zone.parquet", index=False)
    query("""
        select date_trunc('month', trip_date)::date as month_start, pickup_hour, is_weekday, service, pu_borough, trip_flow,
               sum(trips) trips, sum(trip_minutes) trip_minutes, sum(trip_miles) trip_miles,
               sum(passenger_fare) passenger_fare, sum(driver_earnings) driver_earnings
        from marts.fct_trips_hourly_segment group by all
    """).to_csv(EXTRACTS / "trips_monthly_hour_borough.csv", index=False)
    pd.DataFrame([{"flow": f, "outcome": o, **{k: v for k, v in r.items() if not isinstance(v, (list, dict))}}
                  for f, d in primary.items() for o, r in d.items()]).to_csv(EXTRACTS / "primary_effects.csv", index=False)
    for f, v in es.items():
        v.assign(flow=f).to_csv(EXTRACTS / f"event_study_{f}.csv", index=False)

    save_json(results, "results.json")
    log("saved results", t0)
    figures.make_all(results)
    log("figures", t0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    main(ap.parse_args().quick)
