{# Fails for rows where the column falls outside [min_value, max_value]. #}
{% test value_between(model, column_name, min_value, max_value) %}
select * from {{ model }}
where {{ column_name }} is not null
  and ({{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }})
{% endtest %}

{# Fails when the combination of columns is not unique (a dependency-free unique_combination_of_columns). #}
{% test unique_combination(model, combination_of_columns) %}
select {{ combination_of_columns | join(', ') }}, count(*) as n
from {{ model }}
group by all
having count(*) > 1
{% endtest %}

{# Fails when the table has fewer rows than expected. #}
{% test min_row_count(model, min_rows) %}
select count(*) as n from {{ model }} having count(*) < {{ min_rows }}
{% endtest %}
