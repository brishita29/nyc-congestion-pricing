{{ config(materialized='table') }}
-- The one heavy scan: every raw trip, aggregated to date x hour x service x provider x pickup zone
-- x drop-off zone class. All marts derive from this table. Invalid trips are kept (is_valid = false)
-- so data-quality reporting can reconcile back to raw row counts.
select
    t.pickup_date,
    t.pickup_hour,
    t.source_month,
    t.service,
    t.provider,
    t.pu_zone_id,
    coalesce(dz.crz_status, 'unknown')          as do_crz_status,
    t.is_valid,
    t.is_peak_toll_period,
    count(*)                                    as trips,
    sum(t.trip_minutes)                         as trip_minutes,
    sum(t.trip_miles)                           as trip_miles,
    sum(t.passenger_fare)                       as passenger_fare,
    sum(t.total_paid)                           as total_paid,
    sum(t.tips)                                 as tips,
    sum(t.cbd_fee)                              as cbd_fee,
    sum(t.driver_earnings)                      as driver_earnings,
    count_if(t.cbd_fee > 0)                     as trips_with_cbd_fee,
    count_if(not t.dq_in_file_month)            as dq_fail_month,
    count_if(not coalesce(t.dq_duration_ok, false)) as dq_fail_duration,
    count_if(not coalesce(t.dq_distance_ok, false)) as dq_fail_distance,
    count_if(not t.dq_speed_ok)                 as dq_fail_speed,
    count_if(not t.dq_fare_ok)                  as dq_fail_fare,
    count_if(not coalesce(t.dq_zone_known, false)) as dq_fail_zone
from {{ ref('int_trips') }} t
left join {{ ref('dim_zones') }} dz on dz.zone_id = t.do_zone_id
group by all
