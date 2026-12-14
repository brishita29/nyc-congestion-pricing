{# Parse the YYYY-MM month out of a TLC file name such as .../yellow_tripdata_2025-01.parquet #}
{% macro source_month_from_filename(col) -%}
    cast({{ regex_group(col, '([0-9]{4}-[0-9]{2})[.]parquet$') }} || '-01' as date)
{%- endmacro %}

{# Congestion-pricing peak toll period: weekdays 05:00-21:00, weekends 09:00-21:00. #}
{% macro is_peak_toll_period(ts) -%}
    case
        when {{ iso_dow(ts) }} between 1 and 5 then hour({{ ts }}) between 5 and 20
        else hour({{ ts }}) between 9 and 20
    end
{%- endmacro %}
