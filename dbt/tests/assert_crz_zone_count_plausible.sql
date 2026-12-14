-- Manhattan below 60th St spans roughly 30-40 TLC zones; a count outside 25-45 means the
-- fee-share threshold or the source data changed and the treatment definition needs review.
select count(*) as crz_zones
from {{ ref('dim_zones') }}
where crz_status = 'crz'
having count(*) not between 25 and 45
