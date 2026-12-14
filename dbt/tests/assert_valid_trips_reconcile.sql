-- The daily fact must hold exactly the valid trips from the aggregate (no rows lost in joins).
with a as (select sum(trips) n from {{ ref('int_trip_agg_hourly') }} where is_valid and pickup_date >= {{ date_lit(var('analysis_start_date')) }}),
     b as (select sum(trips) n from {{ ref('fct_trips_daily_zone') }})
select a.n, b.n from a, b where a.n <> b.n
