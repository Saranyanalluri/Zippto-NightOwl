WITH bands AS (
    SELECT is_night, SUM(order_count) AS delivered_orders,
           SUM(contribution_before_fixed_q4) AS before_fixed_q4,
           SUM(fixed_cost_paise) AS fixed_cost_paise,
           SUM(contribution_before_fixed_q4 - 100 * fixed_cost_paise) AS after_fixed_q4
    FROM launch_contribution_facts
    GROUP BY is_night
)
SELECT CASE is_night WHEN 1 THEN 'night' ELSE 'day' END AS label,
       after_fixed_q4 AS numerator, delivered_orders AS denominator,
       after_fixed_q4 / 10000.0 / NULLIF(delivered_orders, 0) AS answer,
       before_fixed_q4, fixed_cost_paise
FROM bands
ORDER BY is_night DESC;
