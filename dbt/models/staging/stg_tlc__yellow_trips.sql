-- Yellow taxi trips, renamed to the project's common trip schema. No rows are dropped here;
-- validity flags are applied in int_trips.
select
    'yellow'                                            as service,
    case vendorid when 1 then 'Creative Mobile' when 2 then 'Curb' when 6 then 'Myle' when 7 then 'Helix' else 'Other' end
                                                        as provider,
    {{ source_month_from_filename('filename') }}        as source_month,
    tpep_pickup_datetime                                as pickup_at,
    tpep_dropoff_datetime                               as dropoff_at,
    cast(pulocationid as integer)                               as pu_zone_id,
    cast(dolocationid as integer)                               as do_zone_id,
    trip_distance                                       as trip_miles,
    {{ seconds_between('tpep_pickup_datetime', 'tpep_dropoff_datetime') }} / 60.0
                                                        as trip_minutes,
    fare_amount                                         as passenger_fare,
    coalesce(tip_amount, 0)                             as tips,
    coalesce(tolls_amount, 0)                           as tolls,
    coalesce(cbd_congestion_fee, 0)                     as cbd_fee,
    total_amount                                        as total_paid,
    -- Taxi drivers keep the metered fare plus tips (lease costs are not in TLC data).
    fare_amount + coalesce(tip_amount, 0)               as driver_earnings
from {{ source('tlc_raw', 'yellow') }}
