-- High-volume FHV (Uber/Lyft) trips, renamed to the project's common trip schema.
select
    'fhvhv'                                             as service,
    case hvfhs_license_num when 'HV0003' then 'Uber' when 'HV0005' then 'Lyft'
                           when 'HV0002' then 'Juno' when 'HV0004' then 'Via' else 'Other' end
                                                        as provider,
    {{ source_month_from_filename('filename') }}        as source_month,
    pickup_datetime                                     as pickup_at,
    dropoff_datetime                                    as dropoff_at,
    cast(pulocationid as integer)                               as pu_zone_id,
    cast(dolocationid as integer)                               as do_zone_id,
    trip_miles,
    trip_time / 60.0                                    as trip_minutes,
    base_passenger_fare                                 as passenger_fare,
    coalesce(tips, 0)                                   as tips,
    coalesce(tolls, 0)                                  as tolls,
    coalesce(cbd_congestion_fee, 0)                     as cbd_fee,
    base_passenger_fare + coalesce(tolls, 0) + coalesce(bcf, 0) + coalesce(sales_tax, 0)
        + coalesce(congestion_surcharge, 0) + coalesce(airport_fee, 0)
        + coalesce(cbd_congestion_fee, 0) + coalesce(tips, 0)
                                                        as total_paid,
    driver_pay + coalesce(tips, 0)                      as driver_earnings
from {{ source('tlc_raw', 'fhvhv') }}
