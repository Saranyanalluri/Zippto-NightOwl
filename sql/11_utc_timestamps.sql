SELECT 'raw UTC rows' AS label,
       COUNT(*) FILTER (WHERE raw_timezone = 'UTC') AS numerator,
       NULL AS denominator,
       COUNT(*) FILTER (WHERE raw_timezone = 'UTC') AS answer,
       COUNT(*) AS raw_population_rows
FROM order_lineage;
