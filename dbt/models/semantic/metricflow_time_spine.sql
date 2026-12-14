{{ config(materialized='table', schema='marts') }}
{{ day_spine('2023-01-01', '2027-12-31') }}
