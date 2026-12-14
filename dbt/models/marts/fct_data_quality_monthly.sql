-- Raw-to-valid reconciliation per service and source file month.
select
    source_month,
    service,
    sum(trips)                                                  as raw_trips,
    sum(case when is_valid then trips else 0 end)               as valid_trips,
    sum(case when is_valid then trips else 0 end) / sum(trips)  as valid_share,
    sum(dq_fail_month)                                          as fail_outside_file_month,
    sum(dq_fail_duration)                                       as fail_duration,
    sum(dq_fail_distance)                                       as fail_distance,
    sum(dq_fail_speed)                                          as fail_speed,
    sum(dq_fail_fare)                                           as fail_fare,
    sum(dq_fail_zone)                                           as fail_unknown_zone
from {{ ref('int_trip_agg_hourly') }}
group by 1, 2
