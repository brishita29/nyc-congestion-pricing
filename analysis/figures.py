"""Static figures for the README and memo (matplotlib, PNG)."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .common import FIGURES

BLUE, ORANGE, GRAY, TEXT, MUTED, GRID = "#257de0", "#f47230", "#8a8a8a", "#191919", "#666666", "#e6e6e6"
FLOW_LABEL = {"within_crz": "Trips within the zone", "crz_inbound": "Trips into the zone",
              "crz_outbound": "Trips out of the zone"}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": MUTED,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "axes.titleweight": "bold", "axes.titlesize": 11,
    "axes.titlecolor": TEXT, "axes.titlelocation": "left", "figure.dpi": 150, "savefig.bbox": "tight",
})


def _launch(ax, y=None):
    ax.axvline(pd.Timestamp("2025-01-05"), color=TEXT, lw=0.8, ls="--")
    ax.text(pd.Timestamp("2025-01-20"), y if y is not None else ax.get_ylim()[1], "Tolling starts\n5 Jan 2025",
            va="top", fontsize=8, color=MUTED)


def event_study(results: dict) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6), sharey=True)
    for ax, f in zip(axes, ("within_crz", "crz_inbound")):
        d = pd.DataFrame(results["event_study_imputation"][f])
        d["date"] = pd.to_datetime(d.month + "-15")
        pre, post = d[d.period == "pre"], d[d.period == "post"]
        ax.axhline(0, color=GRAY, lw=0.8)
        ax.plot(pre.date, pre.pct, color=GRAY, lw=2, marker="o", ms=3, label="Pre-launch fit (should be ~0)")
        ax.fill_between(post.date, post.pct_low, post.pct_high, color=BLUE, alpha=0.18, lw=0)
        ax.plot(post.date, post.pct, color=BLUE, lw=2, marker="o", ms=3, label="Effect, 95% CI")
        ax.set_title(FLOW_LABEL[f])
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
        _launch(ax)
    axes[0].set_ylabel("Speed vs. counterfactual (%)")
    axes[1].legend(frameon=False, fontsize=8, loc="lower right")
    fig.suptitle("Monthly effect of congestion pricing on taxi and Uber/Lyft trip speeds", x=0.01, ha="left",
                 fontweight="bold", color=TEXT)
    fig.savefig(FIGURES / "event_study.png")
    plt.close(fig)


def naive_event_study(results: dict) -> None:
    fig, ax = plt.subplots(figsize=(10, 3.4))
    for f, c in (("within_crz", BLUE), ("crz_inbound", ORANGE)):
        d = pd.DataFrame(results["event_study_twfe_naive"][f])
        d["date"] = pd.to_datetime(d.month + "-15")
        ax.plot(d.date, np.expm1(d.coef) * 100, color=c, lw=2, marker="o", ms=3, label=FLOW_LABEL[f])
    ax.axhline(0, color=GRAY, lw=0.8)
    _launch(ax)
    ax.set_ylabel("vs. Dec 2024 (%)")
    ax.set_title("Why a plain DiD misleads: relative CRZ speeds swing every autumn, before and after the toll")
    ax.legend(frameon=False, fontsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    fig.savefig(FIGURES / "naive_event_study.png")
    plt.close(fig)


def synthetic(results: dict) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6))
    for ax, f in zip(axes, ("within_crz", "crz_inbound")):
        s = pd.DataFrame(results["synthetic_control"][f]["series"])
        s["date"] = pd.to_datetime(s.week_start)
        ax.plot(s.date, s.synthetic_mph, color=GRAY, lw=1.6, label="Synthetic control")
        ax.plot(s.date, s.crz_mph, color=BLUE, lw=1.6, label=FLOW_LABEL[f])
        r = results["synthetic_control"][f]
        ax.set_title(f"{FLOW_LABEL[f]}: {r['effect_pct']:+.1f}% (placebo p = {r['placebo_p_value']:.2f})")
        ax.set_ylabel("Average speed (mph)")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
        _launch(ax)
        ax.legend(frameon=False, fontsize=8, loc="lower left")
    fig.savefig(FIGURES / "synthetic_control.png")
    plt.close(fig)


def robustness(results: dict) -> None:
    r = pd.DataFrame(results["robustness"])
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
    for ax, f in zip(axes, ("within_crz", "crz_inbound")):
        d = r[r.flow == f].iloc[::-1].reset_index(drop=True)
        y = np.arange(len(d))
        prim = d.spec.str.startswith("Primary")
        plac = d.spec.str.contains("lacebo")
        colors = np.where(prim, BLUE, np.where(plac, ORANGE, GRAY))
        ax.hlines(y, d.pct_low, d.pct_high, color=colors, lw=2)
        ax.scatter(d.pct, y, color=colors, s=30, zorder=3)
        ax.axvline(0, color=TEXT, lw=0.8)
        ax.set_yticks(y, d.spec, fontsize=8)
        ax.set_title(FLOW_LABEL[f])
        ax.set_xlabel("Effect on speed (%), 95% CI")
    fig.suptitle("Robustness: the into-zone gain survives every check; the within-zone estimate depends on the model and fails its placebo",
                 x=0.01, ha="left", fontweight="bold", color=TEXT)
    fig.savefig(FIGURES / "robustness.png")
    plt.close(fig)


def by_hour(results: dict) -> None:
    h = pd.DataFrame(results["by_hour"])
    h = h[h.day_type == "weekday"]
    fig, ax = plt.subplots(figsize=(10, 3.4))
    for f, c, off in (("within_crz", BLUE, -0.15), ("crz_inbound", ORANGE, 0.15)):
        d = h[h.flow == f]
        ax.vlines(d.hour + off, d.pct_low, d.pct_high, color=c, lw=1.6)
        ax.scatter(d.hour + off, d.pct, color=c, s=18, label=FLOW_LABEL[f], zorder=3)
    ax.axhline(0, color=TEXT, lw=0.8)
    ax.axvspan(4.5, 20.5, color=GRID, alpha=0.5, lw=0)
    ax.text(5, ax.get_ylim()[1], "Peak toll ($9) 5am-9pm", va="top", fontsize=8, color=MUTED)
    ax.set_xticks(range(24))
    ax.set_xlabel("Pickup hour (weekdays, Uber/Lyft trips)")
    ax.set_ylabel("Effect on speed (%)")
    ax.set_title("Speed gains are spread across the day, not concentrated in the tolled hours")
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    fig.savefig(FIGURES / "effect_by_hour.png")
    plt.close(fig)


def make_all(results: dict) -> None:
    FIGURES.mkdir(parents=True, exist_ok=True)
    for fn in (event_study, naive_event_study, synthetic, robustness, by_hour):
        fn(results)
