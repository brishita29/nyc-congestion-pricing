-- Analysis-ready panel for the causal models: one row per pickup zone x ISO week x service
-- x trip flow x toll period.
--   within_crz   : start and end inside the Congestion Relief Zone        (treated)
--   crz_inbound  : start outside, end inside (crosses into the zone)      (treated)
--   crz_outbound : start inside, end outside                              (treated)
--   outside_only : start and end outside the zone, airports excluded      (control)
-- toll_period: 'peak' = weekdays 05-21h and weekends 09-21h (the $9 car toll); else 'overnight'.
-- Partial weeks at the panel's edges are dropped.
with d as (
    select * from {{ ref('fct_trips_daily_zone') }}
    where trip_flow in ('within_crz', 'crz_inbound', 'crz_outbound', 'outside_only')
),
weekly as (
    select
        week_start,
        service,
        pu_zone_id,
        trip_flow,
        case when is_peak_toll_period then 'peak' else 'overnight' end as toll_period,
        any_value(pu_zone_name)                     as pu_zone_name,
        any_value(pu_borough)                       as pu_borough,
        count(distinct trip_date)                   as days_observed,
        sum(trips)                                  as trips,
        sum(trip_minutes)                           as trip_minutes,
        sum(trip_miles)                             as trip_miles,
        sum(passenger_fare)                         as passenger_fare,
        sum(total_paid)                             as total_paid,
        sum(driver_earnings)                        as driver_earnings,
        sum(cbd_fee)                                as cbd_fee
    from d
    group by all
),
edges as (select min(trip_date) lo, max(trip_date) hi from {{ ref('fct_trips_daily_zone') }})
select
    w.*,
    w.trip_flow <> 'outside_only'                               as is_treated,
    -- Tolling began Sunday 5 Jan 2025, so the first full post week starts Monday 6 Jan 2025;
    -- the week of 30 Dec 2024 (6 untolled days + 1 tolled day) is flagged as a transition week.
    w.week_start >= {{ add_days(date_lit(var('policy_start_date')), 1) }}  as is_post_policy,
    w.week_start = {{ add_days(date_lit(var('policy_start_date')), -6) }}   as is_transition_week,
    w.trip_miles / nullif(w.trip_minutes / 60.0, 0)             as avg_speed_mph,
    w.trip_minutes / nullif(w.trips, 0)                         as avg_trip_minutes,
    w.trip_minutes / nullif(w.trip_miles, 0)                    as minutes_per_mile,
    w.trip_miles / nullif(w.trips, 0)                           as avg_trip_miles,
    w.passenger_fare / nullif(w.trips, 0)                       as avg_passenger_fare,
    w.driver_earnings / nullif(w.trip_minutes / 60.0, 0)        as driver_earnings_per_hour,
    dz.is_spillover_ring
from weekly w
join {{ ref('dim_zones') }} dz on dz.zone_id = w.pu_zone_id
cross join edges e
-- keep whole weeks only (a zone with a quiet day still counts; the calendar week must be complete)
where w.week_start >= e.lo and {{ add_days('w.week_start', 6) }} <= e.hi
