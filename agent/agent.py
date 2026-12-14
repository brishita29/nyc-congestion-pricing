"""Plain-English Q&A over the congestion-pricing metric layer.

    python -m agent.agent "How did Midtown trip times change on weekdays?"
    python -m agent.agent            # interactive

Claude (via the Anthropic API tool runner) answers by calling four tools that wrap the
metric layer in agent/metric_layer.py. It never writes SQL itself; every number it quotes
comes from a tool result, and it shows the SQL that produced it.

Auth: `ant auth login` (or set ANTHROPIC_API_KEY). Model: claude-opus-5-5.
"""
from __future__ import annotations

import json
import sys

import anthropic
from anthropic import beta_tool

from . import metric_layer as ml

MODEL = "claude-opus-5-5"

SYSTEM = """You are an analytics assistant for a study of New York City's congestion pricing
(tolling of Manhattan at and below 60th Street began on 5 January 2025). You answer questions
about NYC yellow-taxi and Uber/Lyft (HVFHV) trips from Jan 2023 onward using the tools only.

How to answer
- Call describe_metric_layer first if you are unsure of metric or dimension names.
- Use find_zones to turn a place name ("Midtown", "JFK") into exact TLC zone names. "Midtown"
  covers several zones (Midtown Center, Midtown East, Midtown North, Midtown South); filter on all
  of them unless the user names one.
- For "how did X change" questions, use compare_periods with matching calendar windows
  (e.g. Feb-Oct 2024 vs Feb-Oct 2025) so seasonality does not masquerade as change.
- A before/after change is descriptive. If the user asks whether congestion pricing *caused*
  something, call get_causal_estimates and quote the counterfactual-adjusted effect with its 95%
  interval, and say which of the two kinds of number you are giving.
- Quote numbers with units and the exact filters used. Keep answers short: the answer first,
  then one or two supporting lines, then the SQL in a code block.
- If a question cannot be answered from these data (e.g. private cars, subway, air quality), say so.

Definitions: avg_speed_mph = total miles / total trip hours; avg_trip_minutes = trip minutes per
trip; trip_flow within_crz = starts and ends inside the zone; crz_inbound = enters it;
is_peak_toll_period = weekdays 05-21h, weekends 09-21h; driver earnings = pay + tips (HVFHV) or
metered fare + tips (yellow)."""


def _df_json(df, limit: int = 200) -> str:
    return df.head(limit).to_json(orient="records", date_format="iso", double_precision=4)


@beta_tool
def describe_metric_layer() -> str:
    """List the available metrics, dimensions (with allowed values), time grains and data range."""
    return json.dumps(ml.describe(), default=str)


@beta_tool
def find_zones(search: str) -> str:
    """Find TLC taxi zones whose name or borough contains the search text.

    Args:
        search: Part of a zone or borough name, e.g. "Midtown" or "Williamsburg".
    """
    return _df_json(ml.find_zones(search))


@beta_tool
def query_metrics(
    metrics: list[str],
    group_by: list[str] | None = None,
    filters: dict[str, list] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    time_grain: str | None = None,
) -> str:
    """Compute metrics from the metric layer, optionally grouped and filtered.

    Args:
        metrics: Metric names, e.g. ["avg_trip_minutes", "trips"].
        group_by: Dimension names to group by, e.g. ["pu_borough"] or ["pickup_hour"].
        filters: Dimension -> list of allowed values, e.g. {"pu_zone_name": ["Midtown Center"], "is_weekday": [true]}.
        start_date: Inclusive start date, YYYY-MM-DD.
        end_date: Inclusive end date, YYYY-MM-DD.
        time_grain: One of day, week, month, quarter, year to add a time series.
    """
    try:
        sql, params = ml.compile_query(metrics=metrics, group_by=group_by, filters=filters,
                                       start_date=start_date, end_date=end_date, time_grain=time_grain)
        df = ml.run_query(metrics=metrics, group_by=group_by, filters=filters,
                          start_date=start_date, end_date=end_date, time_grain=time_grain)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    return json.dumps({"sql": sql, "params": params, "rows": json.loads(_df_json(df))}, default=str)


@beta_tool
def compare_periods(
    metric: str,
    before_start: str,
    before_end: str,
    after_start: str,
    after_end: str,
    filters: dict[str, list] | None = None,
    group_by: list[str] | None = None,
) -> str:
    """Compare one metric between two date windows and return the percent change (descriptive, not causal).

    Args:
        metric: Metric name, e.g. "avg_trip_minutes".
        before_start: Start of the earlier window, YYYY-MM-DD.
        before_end: End of the earlier window, YYYY-MM-DD.
        after_start: Start of the later window, YYYY-MM-DD.
        after_end: End of the later window, YYYY-MM-DD.
        filters: Dimension -> list of values, as in query_metrics.
        group_by: Optional dimensions to break the comparison down by.
    """
    try:
        df = ml.compare_periods(metric, (before_start, before_end), (after_start, after_end), filters, group_by)
        sql, params = ml.compile_query(metrics=[metric], group_by=group_by, filters=filters,
                                       start_date=before_start, end_date=before_end)
    except ValueError as e:
        return json.dumps({"error": str(e)})
    return json.dumps({"sql_template": sql, "rows": json.loads(_df_json(df))}, default=str)


@beta_tool
def get_causal_estimates(flow: str | None = None) -> str:
    """Return the causal effect estimates of congestion pricing (counterfactual-adjusted, with 95% CIs).

    Args:
        flow: Optional trip flow: within_crz, crz_inbound or crz_outbound. Omit for all.
    """
    return json.dumps(ml.causal_estimates(flow), default=str)


TOOLS = [describe_metric_layer, find_zones, query_metrics, compare_periods, get_causal_estimates]


def ask(question: str, client: anthropic.Anthropic | None = None, verbose: bool = False) -> str:
    client = client or anthropic.Anthropic()
    runner = client.beta.messages.tool_runner(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        thinking={"type": "adaptive"},
        output_config={"effort": "medium"},
        # If a safety classifier declines, the API re-runs the request on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        tools=TOOLS,
        messages=[{"role": "user", "content": question}],
    )
    final = None
    for message in runner:
        final = message
        if verbose:
            for block in message.content:
                if block.type == "tool_use":
                    print(f"  -> {block.name}({json.dumps(block.input)[:200]})", file=sys.stderr)
    if final is None:
        return ""
    if final.stop_reason == "refusal":
        return "The model declined to answer this question."
    return "".join(b.text for b in final.content if b.type == "text")


def main() -> None:
    if len(sys.argv) > 1:
        print(ask(" ".join(sys.argv[1:]), verbose=True))
        return
    print("Ask about NYC congestion pricing (Ctrl-D to quit).")
    for line in sys.stdin:
        if line.strip():
            print(ask(line.strip(), verbose=True), "\n")


if __name__ == "__main__":
    main()
