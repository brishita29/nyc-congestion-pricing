{#
  Warehouse-portable helpers. The models run unchanged on DuckDB (local), Snowflake and
  Databricks; anything dialect-specific lives here, dispatched on target.type.
#}

{# A date literal, e.g. {{ date_lit(var('policy_start_date')) }} -> cast('2025-01-05' as date) #}
{% macro date_lit(value) -%}
    cast('{{ value }}' as date)
{%- endmacro %}

{# ISO day of week: Monday = 1 ... Sunday = 7 #}
{% macro iso_dow(ts) -%}{{ return(adapter.dispatch('iso_dow')(ts)) }}{%- endmacro %}
{% macro default__iso_dow(ts) -%}isodow({{ ts }}){%- endmacro %}
{% macro snowflake__iso_dow(ts) -%}dayofweekiso({{ ts }}){%- endmacro %}
{% macro databricks__iso_dow(ts) -%}extract(dayofweek_iso from {{ ts }}){%- endmacro %}

{# Week start (Monday) as a date #}
{% macro week_start(d) -%}cast(date_trunc('week', {{ d }}) as date){%- endmacro %}
{% macro month_start(d) -%}cast(date_trunc('month', {{ d }}) as date){%- endmacro %}

{# Whole seconds between two timestamps #}
{% macro seconds_between(start_ts, end_ts) -%}{{ return(adapter.dispatch('seconds_between')(start_ts, end_ts)) }}{%- endmacro %}
{% macro default__seconds_between(start_ts, end_ts) -%}date_diff('second', {{ start_ts }}, {{ end_ts }}){%- endmacro %}
{% macro snowflake__seconds_between(start_ts, end_ts) -%}datediff('second', {{ start_ts }}, {{ end_ts }}){%- endmacro %}
{% macro databricks__seconds_between(start_ts, end_ts) -%}timestampdiff(SECOND, {{ start_ts }}, {{ end_ts }}){%- endmacro %}

{# Whole months between two dates #}
{% macro months_between(start_d, end_d) -%}{{ return(adapter.dispatch('months_between')(start_d, end_d)) }}{%- endmacro %}
{% macro default__months_between(start_d, end_d) -%}date_diff('month', {{ start_d }}, {{ end_d }}){%- endmacro %}
{% macro snowflake__months_between(start_d, end_d) -%}datediff('month', {{ start_d }}, {{ end_d }}){%- endmacro %}
{% macro databricks__months_between(start_d, end_d) -%}timestampdiff(MONTH, {{ start_d }}, {{ end_d }}){%- endmacro %}

{# Add n days / months to a date, returning a date #}
{% macro add_days(d, n) -%}{{ return(adapter.dispatch('add_days')(d, n)) }}{%- endmacro %}
{% macro default__add_days(d, n) -%}cast({{ d }} + interval ({{ n }}) day as date){%- endmacro %}
{% macro snowflake__add_days(d, n) -%}dateadd('day', {{ n }}, {{ d }}){%- endmacro %}
{% macro databricks__add_days(d, n) -%}date_add({{ d }}, {{ n }}){%- endmacro %}

{% macro add_months(d, n) -%}{{ return(adapter.dispatch('add_months')(d, n)) }}{%- endmacro %}
{% macro default__add_months(d, n) -%}cast({{ d }} + interval ({{ n }}) month as date){%- endmacro %}
{% macro snowflake__add_months(d, n) -%}dateadd('month', {{ n }}, {{ d }}){%- endmacro %}
{% macro databricks__add_months(d, n) -%}add_months({{ d }}, {{ n }}){%- endmacro %}

{# Capture group 1 of a regex #}
{% macro regex_group(col, pattern) -%}{{ return(adapter.dispatch('regex_group')(col, pattern)) }}{%- endmacro %}
{% macro default__regex_group(col, pattern) -%}regexp_extract({{ col }}, '{{ pattern }}', 1){%- endmacro %}
{% macro snowflake__regex_group(col, pattern) -%}regexp_substr({{ col }}, '{{ pattern }}', 1, 1, 'e', 1){%- endmacro %}

{# One row per day between two dates (inclusive), column date_day #}
{% macro day_spine(start_date, end_date) -%}{{ return(adapter.dispatch('day_spine')(start_date, end_date)) }}{%- endmacro %}
{% macro default__day_spine(start_date, end_date) -%}
select cast(unnest(generate_series(date '{{ start_date }}', date '{{ end_date }}', interval 1 day)) as date) as date_day
{%- endmacro %}
{% macro snowflake__day_spine(start_date, end_date) -%}
select dateadd('day', seq4(), '{{ start_date }}'::date) as date_day
from table(generator(rowcount => 3000))
where dateadd('day', seq4(), '{{ start_date }}'::date) <= '{{ end_date }}'::date
{%- endmacro %}
{% macro databricks__day_spine(start_date, end_date) -%}
select explode(sequence(date '{{ start_date }}', date '{{ end_date }}', interval 1 day)) as date_day
{%- endmacro %}
