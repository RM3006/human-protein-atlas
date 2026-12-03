{% macro bronze_view_sql(view_name, path) %}
{% if target.name in ['ci', 'docs'] or var('use_bronze_parquet_views', false) %}
CREATE OR REPLACE VIEW bronze.{{ view_name }} AS
SELECT * FROM read_parquet('{{ path }}')
{% else %}
SELECT 1
{% endif %}
{% endmacro %}

{% macro ml_view_sql(view_name, path) %}
{% if target.name in ['ci', 'docs'] %}
CREATE OR REPLACE VIEW ml.{{ view_name }} AS
SELECT * FROM read_parquet('{{ path }}')
{% else %}
CREATE OR REPLACE VIEW ml.{{ view_name }} AS
SELECT * FROM main.{{ view_name }}
{% endif %}
{% endmacro %}
