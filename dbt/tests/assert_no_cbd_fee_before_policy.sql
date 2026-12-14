-- The CBD congestion fee did not exist before 5 Jan 2025. The fee is assessed when a vehicle
-- is in the zone, so trips picked up late on 4 Jan that ran past midnight legitimately carry
-- it (about 0.2% of that day's trips in practice). Fail on any fee earlier than that, or on
-- more than 1% of trips charged on the eve.
select trip_date, service, sum(trips_with_cbd_fee) as charged, sum(trips) as trips
from {{ ref('fct_trips_daily_zone') }}
where trip_date < {{ date_lit(var('policy_start_date')) }}
group by all
having (trip_date < {{ add_days(date_lit(var('policy_start_date')), -1) }} and sum(cbd_fee) > 0)
    or sum(trips_with_cbd_fee) > 0.01 * sum(trips)
