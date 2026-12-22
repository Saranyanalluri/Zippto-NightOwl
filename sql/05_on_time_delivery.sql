WITH durations AS (
    SELECT is_night, COUNT(*) AS delivered_orders,
           COUNT(*) FILTER (
               WHERE delivered_tenths_minute IS NOT NULL AND promised_minutes IS NOT NULL
           ) AS known_durations,
           COUNT(*) FILTER (
               WHERE delivered_tenths_minute <= promised_minutes * 10
           ) AS on_time_orders
    FROM launch_delivered_orders
    GROUP BY is_night
)
SELECT CASE is_night WHEN 1 THEN 'night' ELSE 'day' END AS label,
       on_time_orders AS numerator, known_durations AS denominator,
       100.0 * on_time_orders / NULLIF(known_durations, 0) AS answer,
       delivered_orders, delivered_orders - known_durations AS missing_duration_orders
FROM durations
ORDER BY is_night DESC;
