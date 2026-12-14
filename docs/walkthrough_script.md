# Walkthrough script (about 4 minutes)

Record with any screen recorder (Loom, QuickTime, OBS). Each section lists what to show and what to say.

**0:00 – Hook (show the dashboard header)**
"New York started charging a congestion toll in January 2025. Did it work? I took every taxi and Uber/Lyft trip from 2023 to October 2026, 1.09 billion trips, and measured the causal effect."

**0:20 – Pipeline (show `airflow/dags/tlc_congestion_pricing_dag.py`, then `dbt/models/`)**
"An Airflow DAG pulls each monthly TLC file, checks it landed, and runs dbt. dbt models the raw Parquet in DuckDB through staging, intermediate and mart layers, with 54 data tests: for example, that no CBD fee was charged before launch and that every zone in the toll zone is in Manhattan. I derived the zone itself from the data: the zones whose internal trips carry the fee."

**1:00 – Metric layer (show `semantic_layer.yml`)**
"Speed, trip time, fares, zone revenue and driver earnings are defined once here. The dashboard and the AI agent both read these definitions, so a number means the same thing everywhere."

**1:20 – Why not a simple before/after (show `naive_event_study.png`)**
"A naive difference-in-differences fails: the zone has its own autumn slowdown and a pre-existing trend. So I used an imputation estimator that learns each zone's seasonality and trend from pre-toll data, then predicts what would have happened without the toll."

**1:50 – The result (show `event_study.png` and the dashboard's monthly chart)**
"Trips into the zone got 2.2% faster, with a confidence interval of 1.4 to 3 percent. It was strongest in the first months, almost 5%, and has faded to about 1.4% in 2026. Trips inside the zone show no robust change."

**2:20 – Robustness (show `robustness.png`)**
"Every specification lands between 1.4 and 3.5 percent. A fake launch date in July 2024 gives zero. Synthetic control gives about 4.5 percent. I'm also honest about what doesn't hold: the within-zone estimate fails its own placebo, so I don't claim it."

**2:50 – Who benefits (dashboard map and borough panel)**
"The biggest gains went to riders coming in from Brooklyn, Queens and the Bronx, about 3 percent faster. Gains are spread across the day, not just tolled hours."

**3:10 – Money (dashboard summary tiles)**
"Fewer trips entered the zone, costing about 9 million dollars in fare revenue in 2025, while TLC trips paid 141 million in toll fees. Drivers earned more per hour."

**3:30 – AI agent (terminal: `make agent Q="How did Midtown trip times change on weekdays?"`)**
"Finally, a Claude agent answers plain-English questions. It can't write raw SQL: it calls tools that compile queries from the governed metric layer, and it separates descriptive changes from causal estimates."

**3:55 – Close (show the memo)**
"Recommendation: keep the toll, monitor the fade quarterly, and lead with the outer-borough benefit. Code, memo and dashboard are linked in the README."
