WITH night_customers AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM launch_delivered_orders
    WHERE is_night = 1
    GROUP BY customer_id
),
counts AS (
    SELECT COUNT(*) AS night_customers,
           COUNT(*) FILTER (WHERE night_orders >= 2) AS repeat_customers
    FROM night_customers
)
SELECT 'night customers' AS label, repeat_customers AS numerator, night_customers AS denominator,
       100.0 * repeat_customers / NULLIF(night_customers, 0) AS answer
FROM counts;
