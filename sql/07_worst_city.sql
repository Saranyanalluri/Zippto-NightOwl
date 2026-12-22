WITH city_totals AS (
    SELECT city, SUM(order_count) AS night_orders,
           SUM(contribution_before_fixed_q4) AS before_fixed_q4,
           SUM(fixed_cost_paise) AS fixed_cost_paise,
           SUM(contribution_before_fixed_q4 - 100 * fixed_cost_paise) AS after_fixed_q4
    FROM launch_contribution_facts
    WHERE is_night = 1
    GROUP BY city
),
city_rates AS (
    SELECT *, after_fixed_q4 / 10000.0 / NULLIF(night_orders, 0) AS margin_per_order
    FROM city_totals
),
ranked AS (
    SELECT *, DENSE_RANK() OVER (
        ORDER BY margin_per_order IS NULL, margin_per_order
    ) AS city_rank
    FROM city_rates
)
SELECT city AS label, after_fixed_q4 AS numerator, night_orders AS denominator,
       margin_per_order AS answer, city_rank,
       CASE WHEN city_rank = 1 AND margin_per_order < 0 THEN 1 ELSE 0 END AS is_worst_city,
       before_fixed_q4, fixed_cost_paise
FROM ranked
ORDER BY city_rank, city;
