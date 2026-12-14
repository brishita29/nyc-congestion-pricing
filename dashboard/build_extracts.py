"""Write the small, tidy CSVs the dashboard (and Tableau / Power BI) read.

Input : reports/results/results.json (from analysis.run_all), the warehouse, zone shapes.
Output: reports/dashboard/*.csv
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from analysis.common import REPORTS, RESULTS, query

OUT = REPORTS / "dashboard"
FLOW_LABEL = {"within_crz": "Within the zone", "crz_inbound": "Into the zone", "crz_outbound": "Out of the zone"}
OUTCOME_LABEL = {
    "log_speed": "Average speed", "log_trip_minutes": "Average trip time", "log_min_per_mile": "Minutes per mile",
    "log_trip_miles": "Average trip distance", "log_trips": "Trip volume", "log_fare": "Average base fare",
    "log_fare_revenue": "Fare revenue", "log_driver_per_hour": "Driver earnings per engaged hour",
}


def r1(x):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), 2)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    res = json.loads((RESULTS / "results.json").read_text())

    rows = []
    for f, d in res["primary"].items():
        for o, e in d.items():
            rows.append({"flow": f, "flow_label": FLOW_LABEL[f], "outcome": o, "outcome_label": OUTCOME_LABEL[o],
                         "effect_pct": r1(e["pct"]), "ci_low_pct": r1(e["pct_low"]), "ci_high_pct": r1(e["pct_high"]),
                         "p_value": round(e["pvalue"], 3),
                         "effect_2025_pct": r1(np.expm1(next(y["coef"] for y in e["yearly"] if y["year"] == 2025)) * 100),
                         "effect_2026_pct": r1(np.expm1(next((y["coef"] for y in e["yearly"] if y["year"] == 2026), np.nan)) * 100)})
    pd.DataFrame(rows).to_csv(OUT / "effects.csv", index=False)

    m = []
    for f, recs in res["event_study_imputation"].items():
        for r in recs:
            m.append({"flow": f, "month": r["month"], "period": r["period"], "effect_pct": r1(r["pct"]),
                      "ci_low_pct": r1(r.get("pct_low")), "ci_high_pct": r1(r.get("pct_high"))})
    pd.DataFrame(m).to_csv(OUT / "monthly_effects.csv", index=False)

    h = pd.DataFrame(res["by_hour"])
    h = h.assign(effect_pct=h.pct.round(2), ci_low_pct=h.pct_low.round(2), ci_high_pct=h.pct_high.round(2),
                 pre_mph=h.pre_mph.round(2))
    h[["flow", "day_type", "hour", "effect_pct", "ci_low_pct", "ci_high_pct", "pre_mph"]].to_csv(OUT / "hour_effects.csv", index=False)

    shapes = pd.read_csv(REPORTS / "extracts" / "zone_shapes.csv")
    zones = query("select zone_id, zone_name, borough, crz_status from marts.dim_zones")
    z = pd.DataFrame(res["by_zone"])
    # Map value: inside the zone, the within-zone effect of trips picked up there; outside,
    # the effect on trips from that zone into the CRZ.
    inside = z[(z.flow == "within_crz")][["pu_zone_id", "pct", "post_trips"]]
    inbound = z[(z.flow == "crz_inbound")][["pu_zone_id", "pct", "post_trips"]]
    mp = shapes.merge(zones, on="zone_id", how="left")
    mp = mp.merge(pd.concat([inside, inbound]).rename(columns={"pu_zone_id": "zone_id", "pct": "effect_pct"}),
                  on="zone_id", how="left")
    mp["effect_pct"] = mp.effect_pct.round(2)
    mp["map_layer"] = np.where(mp.crz_status == "crz", "Within-zone trips", np.where(mp.effect_pct.notna(), "Trips into the zone", "Not analysed"))
    mp[["zone_id", "zone_name", "borough", "crz_status", "map_layer", "effect_pct", "post_trips", "path", "cx", "cy"]].to_csv(
        OUT / "zone_map.csv", index=False)

    zt = z.merge(zones.rename(columns={"zone_id": "pu_zone_id"})[["pu_zone_id"]], on="pu_zone_id")
    zt = zt.assign(effect_pct=zt.pct.round(2), flow_label=zt.flow.map(FLOW_LABEL), post_trips=zt.post_trips.astype(int))
    zt[["flow", "flow_label", "pu_zone_id", "zone_name", "borough", "effect_pct", "post_trips"]].to_csv(OUT / "zone_effects.csv", index=False)

    b = pd.DataFrame(res["heterogeneity"]["by_borough_inbound"])
    b.assign(effect_pct=b.pct.round(2), post_trips=b.post_trips.astype(int))[["borough", "effect_pct", "post_trips", "n_zones"]].to_csv(
        OUT / "borough_effects.csv", index=False)

    rb = pd.DataFrame(res["robustness"])
    rb = rb.assign(flow_label=rb.flow.map(FLOW_LABEL), effect_pct=rb.pct.round(2), ci_low_pct=rb.pct_low.round(2),
                   ci_high_pct=rb.pct_high.round(2), p_value=rb.pvalue.round(3))
    rb[["flow", "flow_label", "spec", "effect_pct", "ci_low_pct", "ci_high_pct", "p_value"]].to_csv(OUT / "robustness.csv", index=False)

    sc = []
    for f, s in res["synthetic_control"].items():
        for r in s["series"]:
            sc.append({"flow": f, "week_start": r["week_start"], "actual_mph": round(r["crz_mph"], 3),
                       "synthetic_mph": round(r["synthetic_mph"], 3)})
    pd.DataFrame(sc).to_csv(OUT / "synthetic_control.csv", index=False)

    tp = res["heterogeneity"]["toll_period"]
    d = res["descriptives"]
    s = res["synthetic_control"]
    ri = res["randomization_inference"]
    rev = res["primary"]
    summary = {
        "raw_trips": d["raw_trips_total"], "valid_trips": d["valid_trips_total"],
        "first_month": min(t["first_month"] for t in d["totals"])[:7], "last_month": max(t["last_month"] for t in d["totals"])[:7],
        "crz_zones": int(zones.crz_status.eq("crz").sum()),
        "synth_within_pct": r1(s["within_crz"]["effect_pct"]), "synth_within_p": round(s["within_crz"]["placebo_p_value"], 2),
        "synth_inbound_pct": r1(s["crz_inbound"]["effect_pct"]), "synth_inbound_p": round(s["crz_inbound"]["placebo_p_value"], 2),
        "ri_inbound_p": round(ri["crz_inbound"]["perm_p_two_sided"], 3), "ri_within_p": round(ri["within_crz"]["perm_p_two_sided"], 3),
        "inbound_peak_pct": r1(tp["crz_inbound|peak"]["pct"]), "inbound_overnight_pct": r1(tp["crz_inbound|overnight"]["pct"]),
        "within_peak_pct": r1(tp["within_crz|peak"]["pct"]), "within_overnight_pct": r1(tp["within_crz|overnight"]["pct"]),
        "outbound_peak_pct": r1(tp["crz_outbound|peak"]["pct"]), "outbound_overnight_pct": r1(tp["crz_outbound|overnight"]["pct"]),
    }
    for f in ("within_crz", "crz_inbound", "crz_outbound"):
        dl = rev[f]["log_fare_revenue"]["dollars"]
        summary[f"fare_rev_impact_2025_{f}"] = round(dl["2025"]["impact"]) if "2025" in dl else None
        summary[f"fare_rev_actual_2025_{f}"] = round(dl["2025"]["actual"]) if "2025" in dl else None
    fee = pd.DataFrame(d["cbd_fee_collected_on_tlc_trips"])
    summary["cbd_fee_2025"] = round(float(fee[fee.yr == 2025].cbd_fee.sum()))
    summary["cbd_fee_2025_charged_trips"] = int(fee[fee.yr == 2025].charged_trips.sum())
    pd.DataFrame([summary]).to_csv(OUT / "summary.csv", index=False)

    # Jan-Oct of each year, so 2026 (data through October) compares like with like.
    yy = query("""select year(trip_date) yr, trip_flow, sum(trips) trips,
                         sum(trip_miles) / (sum(trip_minutes) / 60) mph, sum(trip_minutes) / sum(trips) avg_minutes
                  from marts.fct_trips_daily_zone
                  where trip_flow in ('within_crz','crz_inbound','crz_outbound','outside_only') and month(trip_date) <= 10
                  group by all order by all""")
    yy = yy.rename(columns={"yr": "year"}).assign(mph=lambda x: x.mph.round(2), avg_minutes=lambda x: x.avg_minutes.round(2))
    yy.to_csv(OUT / "yearly_descriptive.csv", index=False)
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
