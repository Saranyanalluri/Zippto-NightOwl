WITH user_orders AS (
    SELECT customer_id, COUNT(*) AS night_orders
    FROM launch_delivered_orders
    WHERE is_night = 1
    GROUP BY customer_id
),
arms AS (
    SELECT a.experiment_group, COUNT(*) AS assigned_users,
           COALESCE(SUM(o.night_orders), 0) AS night_orders
    FROM experiment_assignments AS a
    LEFT JOIN user_orders AS o USING (customer_id)
    GROUP BY a.experiment_group
),
lift AS (
    SELECT t.night_orders * c.assigned_users - c.night_orders * t.assigned_users AS lift_numerator,
           c.night_orders * t.assigned_users AS lift_denominator
    FROM arms AS t CROSS JOIN arms AS c
    WHERE t.experiment_group = 'free_delivery' AND c.experiment_group = 'control'
),
answers AS (
    SELECT experiment_group AS label, night_orders AS numerator, assigned_users AS denominator,
           1.0 * night_orders / NULLIF(assigned_users, 0) AS answer,
           CASE experiment_group WHEN 'free_delivery' THEN 1 ELSE 2 END AS display_order
    FROM arms
    UNION ALL
    SELECT 'relative lift', lift_numerator, lift_denominator,
           100.0 * lift_numerator / NULLIF(lift_denominator, 0), 3
    FROM lift
)
SELECT label, numerator, denominator, answer
FROM answers
ORDER BY display_order;
