WITH amounts AS (
    SELECT is_night, SUM(refund_total_paise) AS refunded_gmv_paise,
           SUM(gmv_paise) AS gross_gmv_paise
    FROM launch_delivered_orders
    GROUP BY is_night
)
SELECT CASE is_night WHEN 1 THEN 'night' ELSE 'day' END AS label,
       refunded_gmv_paise AS numerator, gross_gmv_paise AS denominator,
       100.0 * refunded_gmv_paise / NULLIF(gross_gmv_paise, 0) AS answer
FROM amounts
ORDER BY is_night DESC;
