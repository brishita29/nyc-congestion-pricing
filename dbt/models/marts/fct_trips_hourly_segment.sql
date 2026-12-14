-- Valid trips per day x hour x service x pickup borough x trip flow: powers the
-- hour-of-day views in the dashboard and the agent.
select
    a.pickup_date                                               as trip_date,
    a.pickup_hour,
    {{ iso_dow('a.pickup_date') }} <= 5                                  as is_weekday,
    a.pickup_date >= {{ date_lit(var('policy_start_date')) }}     as is_post_policy,
    a.is_peak_toll_period,
    a.service,
    pz.borough                                                  as pu_borough,
    pz.crz_status                                               as pu_crz_status,
    a.do_crz_status,
    case
        when pz.crz_status = 'crz' and a.do_crz_status = 'crz' then 'within_crz'
        when pz.crz_status = 'crz' and a.do_crz_status = 'outside' then 'crz_outbound'
        when pz.crz_status = 'outside' and a.do_crz_status = 'crz' then 'crz_inbound'
        when pz.crz_status = 'outside' and a.do_crz_status = 'outside' then 'outside_only'
        else 'other'
    end                                                         as trip_flow,
    sum(a.trips)                                                as trips,
    sum(a.trip_minutes)                                         as trip_minutes,
    sum(a.trip_miles)                                           as trip_miles,
    sum(a.passenger_fare)                                       as passenger_fare,
    sum(a.total_paid)                                           as total_paid,
    sum(a.cbd_fee)                                              as cbd_fee,
    sum(a.driver_earnings)                                      as driver_earnings
from {{ ref('int_trip_agg_hourly') }} a
join {{ ref('dim_zones') }} pz on pz.zone_id = a.pu_zone_id
where a.is_valid and a.pickup_date >= {{ date_lit(var('analysis_start_date')) }}
group by all
