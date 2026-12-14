-- Each service must have every calendar month between the first and last loaded month,
-- with a plausible volume (yellow > 1M trips, HVFHV > 10M trips).
with months as (
    select service, month_start, sum(trips) as trips
    from {{ ref('fct_trips_daily_zone') }}
    group by all
),
bounds as (select service, min(month_start) lo, max(month_start) hi, count(*) n from months group by 1)
select b.service, b.n, {{ months_between('b.lo', 'b.hi') }} + 1 as expected
from bounds b
where b.n <> {{ months_between('b.lo', 'b.hi') }} + 1
union all
select service, null, null from months
where (service = 'yellow' and trips < 1000000) or (service = 'fhvhv' and trips < 10000000)
