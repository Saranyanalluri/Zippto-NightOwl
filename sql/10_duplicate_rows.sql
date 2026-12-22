WITH counts AS (
    SELECT COUNT(*) FILTER (WHERE outcome = 'exact_duplicate') AS exact_surplus_rows,
           COUNT(*) FILTER (WHERE outcome = 'equivalent_duplicate') AS equivalent_surplus_rows
    FROM order_lineage
)
SELECT 'duplicate rows removed' AS label,
       exact_surplus_rows + equivalent_surplus_rows AS numerator,
       NULL AS denominator,
       exact_surplus_rows + equivalent_surplus_rows AS answer,
       exact_surplus_rows, equivalent_surplus_rows
FROM counts;
