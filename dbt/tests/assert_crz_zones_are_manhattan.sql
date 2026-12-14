select * from {{ ref('dim_zones') }}
where crz_status in ('crz', 'boundary') and borough <> 'Manhattan'
