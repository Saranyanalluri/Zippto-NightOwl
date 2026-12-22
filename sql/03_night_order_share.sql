WITH counts AS (
    SELECT COUNT(*) AS total_orders,
           COUNT(*) FILTER (WHERE is_night = 1) AS night_orders
    FROM launch_delivered_orders
),
bands AS (
    SELECT 'night' AS label, night_orders AS order_count, total_orders FROM counts
    UNION ALL
    SELECT 'day', total_orders - night_orders, total_orders FROM counts
)
SELECT label, order_count AS numerator, total_orders AS denominator,
       100.0 * order_count / NULLIF(total_orders, 0) AS answer
FROM bands
ORDER BY label DESC;
