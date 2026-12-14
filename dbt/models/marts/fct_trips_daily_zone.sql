-- Valid trips per day x toll period (peak / overnight) x service x provider x pickup zone x drop-off zone class.
-- Additive measures only (sums and counts); ratios such as speed are computed from sums
-- in the metric layer so they roll up correctly.
with agg as (
    select * from {{ ref('int_trip_agg_hourly') }} where is_valid
)
select
    a.pickup_date                                               as trip_date,
    {{ week_start('a.pickup_date') }}                   as week_start,
    {{ month_start('a.pickup_date') }}                   as month_start,
    {{ iso_dow('a.pickup_date') }} <= 5                                  as is_weekday,
    a.pickup_date >= {{ date_lit(var('policy_start_date')) }}     as is_post_policy,
    a.is_peak_toll_period,
    a.service,
    a.provider,
    a.pu_zone_id,
    pz.zone_name                                                as pu_zone_name,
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
    sum(a.tips)                                                 as tips,
    sum(a.cbd_fee)                                              as cbd_fee,
    sum(a.driver_earnings)                                      as driver_earnings,
    sum(a.trips_with_cbd_fee)                                   as trips_with_cbd_fee
from agg a
join {{ ref('dim_zones') }} pz on pz.zone_id = a.pu_zone_id
where a.pickup_date >= {{ date_lit(var('analysis_start_date')) }}
group by all
