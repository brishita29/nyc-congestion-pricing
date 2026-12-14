"""Tests for the agent's metric-layer compiler (run against the built warehouse)."""
import pytest

from agent import metric_layer as ml


def test_metrics_loaded_from_dbt_yaml():
    m = ml.load_metrics()
    assert {"trips", "avg_speed_mph", "avg_trip_minutes", "zone_fare_revenue", "driver_earnings_per_hour"} <= set(m)
    assert "nullif" in m["avg_speed_mph"].sql  # ratio metrics are ratio-of-sums


def test_unknown_metric_and_dimension_rejected():
    with pytest.raises(ValueError):
        ml.compile_query(metrics=["drop table x"])
    with pytest.raises(ValueError):
        ml.compile_query(metrics=["trips"], group_by=["pu_zone_name; drop table x"])


def test_filter_values_are_bound_not_inlined():
    sql, params = ml.compile_query(metrics=["trips"], filters={"pu_zone_name": ["x'); drop table y; --"]})
    assert "drop table" not in sql and params == ["x'); drop table y; --"]


def test_hourly_routing_and_conflict():
    sql, _ = ml.compile_query(metrics=["trips"], group_by=["pickup_hour"])
    assert ml.HOURLY_TABLE in sql
    with pytest.raises(ValueError):
        ml.compile_query(metrics=["trips"], group_by=["pickup_hour"], filters={"pu_zone_name": ["Midtown Center"]})


def test_daily_and_hourly_tables_agree_on_totals():
    a = ml.run_query(metrics=["trips"], start_date="2024-03-01", end_date="2024-03-31")
    b = ml.run_query(metrics=["trips"], group_by=["pickup_hour"], start_date="2024-03-01", end_date="2024-03-31")
    assert int(a.trips[0]) == int(b.trips.sum())


def test_speed_is_plausible_for_midtown():
    df = ml.run_query(metrics=["avg_speed_mph"], filters={"pu_zone_name": ["Midtown Center"], "trip_flow": ["within_crz"]},
                      start_date="2024-01-01", end_date="2024-12-31")
    assert 4 < df.avg_speed_mph[0] < 12


def test_compare_periods_returns_pct_change():
    df = ml.compare_periods("avg_trip_minutes", ("2024-02-01", "2024-10-31"), ("2025-02-01", "2025-10-31"),
                            filters={"is_weekday": [True]}, group_by=["service"])
    assert set(df.service) == {"yellow", "fhvhv"} and df.change_pct.abs().max() < 50
