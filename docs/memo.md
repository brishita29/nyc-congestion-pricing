# Did NYC congestion pricing work? Executive memo

*Analysis of 1.09B NYC TLC taxi and Uber/Lyft trips, Jan 2023 – Oct 2026.*

## Bottom line
Congestion pricing worked, modestly, for trips entering the zone. Taxi and Uber/Lyft trips into the Congestion Relief Zone got **about 2% faster** (+2.2%, 95% CI 1.4% to 3.0%). The gain was largest in 2025 (+2.8%) and is fading in 2026 (+1.4%). Trips within the zone show **no robust speed change** (+0.5%, CI −0.4% to +1.4%). Trips into and out of the zone fell about 4%. Fare revenue on zone-entry trips fell about **$9M in 2025**, small next to the **$141M** in CBD fees collected on TLC trips.

## Key findings
| Outcome | Into zone | Within zone | Out of zone |
|---|---|---|---|
| Average speed | **+2.2%** [1.4, 3.0] | +0.5% [−0.4, 1.4] | **+1.5%** [0.5, 2.2] |
| Trip time | −1.0% | −1.9% | n/a |
| Trips | **−4.0%** [−5.8, −2.5] | −0.5% (n.s.) | **−3.7%** |
| Fare revenue | **−2.4%** [−3.6, −1.0] | n.s. | n.s. |
| Driver earnings / hour | **+3.4%** [2.9, 3.8] | +7.0% | +4.5% |

- The inbound gain is robust: every spec is +1.4% to +3.5%, a fake launch date gives a null (+0.3%), and synthetic control gives +4.5%.
- It fades: +4.9% in Jan 2025, close to zero by mid-2026.
- Outer-borough riders gained most: Brooklyn +3.7%, Queens +3.2%, Bronx +3.0%, Manhattan about 0%.
- Gains are spread across the day (tolled hours +2.8%, overnight +2.4%).
- The within-zone result fails its placebo test, so no within-zone claim is made.

## Business impact
- Zone-entry fare revenue: about −$9.1M in 2025 on a $490M base.
- CBD fees on TLC trips in 2025: $141.0M across 109.9M trips.
- Driver earnings per hour rose 3.4% (inbound) and 4.5% (outbound).

## Recommendation
1. Keep the toll: robust speed gains at a fare cost far below toll revenue.
2. Watch the fade: re-run quarterly; a gain under 1% should trigger a review of the toll level.
3. Do not claim within-zone decongestion without GPS or sensor data.
4. Lead with the outer-borough rider benefit.

## Method and caveats
Imputation difference-in-differences (Borusyak, Jaravel and Spiess) comparing zone trips with trips that never touch the zone, with seasonality and pre-trend controls and zone-bootstrap CIs. Speed is distance ÷ duration, not GPS. The yellow-taxi control group is thin. 2026 runs through October.
