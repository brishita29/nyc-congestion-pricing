-- TLC zones with their Congestion Relief Zone (CRZ) status.
--   crz       : inside the tolled zone (Manhattan at/below 60th St)
--   boundary  : straddles 60th St or the zone edge; excluded from the causal comparison
--   outside   : clearly outside the zone; the comparison pool
--   airport   : JFK, LaGuardia, Newark; excluded (different trip mix)
--   unknown   : TLC codes 264/265
with fee as (select * from {{ ref('int_zone_cbd_fee_incidence') }})
select
    z.zone_id,
    z.zone_name,
    z.borough,
    z.service_zone,
    f.cbd_fee_share,
    f.intra_zone_trips                                  as intra_zone_trips_6m_post,
    case
        when z.zone_id in (264, 265) or z.borough in ('Unknown', 'N/A') then 'unknown'
        when z.zone_id in (1, 132, 138) then 'airport'
        when z.borough = 'Manhattan' and f.cbd_fee_share >= {{ var('crz_fee_share_threshold') }} then 'crz'
        when z.borough = 'Manhattan' and f.cbd_fee_share >= {{ var('boundary_fee_share_threshold') }} then 'boundary'
        else 'outside'
    end                                                 as crz_status,
    -- Manhattan zones just north of the CRZ (60th-110th St) get their own flag: traffic
    -- diverted around the zone could spill over here, so robustness checks drop them.
    z.borough = 'Manhattan'
        and z.zone_id in (24, 43, 75, 140, 141, 142, 143, 151, 236, 237, 238, 239, 262, 263)
                                                        as is_spillover_ring
from {{ ref('stg_tlc__zones') }} z
left join fee f using (zone_id)
