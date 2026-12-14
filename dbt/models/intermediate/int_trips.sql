{{ config(materialized='view') }}
-- All trips from both services in one schema, with data-quality flags.
-- A trip is valid when its timestamps fall in the file's month, it lasts 1-180 minutes,
-- covers 0.1-100 miles at 1-70 mph, has a non-negative fare and known pickup/drop-off zones.
with unioned as (
    select * from {{ ref('stg_tlc__yellow_trips') }}
    union all
    select * from {{ ref('stg_tlc__fhvhv_trips') }}
),
flagged as (
    select
        *,
        trip_miles / nullif(trip_minutes / 60.0, 0)                          as speed_mph,
        {{ month_start('pickup_at') }} = source_month                   as dq_in_file_month,
        trip_minutes between 1 and 180                                        as dq_duration_ok,
        trip_miles between 0.1 and 100                                        as dq_distance_ok,
        coalesce(trip_miles / nullif(trip_minutes / 60.0, 0) between 1 and 70, false) as dq_speed_ok,
        coalesce(passenger_fare >= 0 and passenger_fare < 1000, false)        as dq_fare_ok,
        pu_zone_id between 1 and 263 and do_zone_id between 1 and 263         as dq_zone_known
    from unioned
)
select
    *,
    cast(pickup_at as date)                                                     as pickup_date,
    hour(pickup_at)                                                           as pickup_hour,
    {{ is_peak_toll_period('pickup_at') }}                                    as is_peak_toll_period,
    coalesce(dq_in_file_month and dq_duration_ok and dq_distance_ok and dq_speed_ok
             and dq_fare_ok and dq_zone_known, false)                         as is_valid
from flagged
