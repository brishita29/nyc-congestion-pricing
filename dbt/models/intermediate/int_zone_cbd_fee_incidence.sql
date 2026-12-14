-- For each pickup zone: the share of yellow-taxi trips that start and end in that same zone
-- and carry the CBD congestion fee, in the first six months after launch. Trips inside the
-- Congestion Relief Zone are charged; trips wholly outside it are not. This lets the data,
-- not a hand-typed list, decide which TLC zones are inside the zone.
select
    pu_zone_id                                  as zone_id,
    count(*)                                    as intra_zone_trips,
    avg(case when cbd_fee > 0 then 1.0 else 0.0 end) as cbd_fee_share
from {{ ref('stg_tlc__yellow_trips') }}
where pu_zone_id = do_zone_id
  and pickup_at >= {{ date_lit(var('policy_start_date')) }}
  and pickup_at <  {{ add_months(date_lit(var('policy_start_date')), 6) }}
  and source_month between cast('2025-01-01' as date) and cast('2025-07-01' as date)
group by 1
