SELECT CASE is_night WHEN 1 THEN 'night' ELSE 'day' END AS label,
       SUM(gmv_paise) AS numerator, COUNT(*) AS denominator,
       SUM(gmv_paise) / 100.0 / COUNT(*) AS answer
FROM launch_delivered_orders
GROUP BY is_night
ORDER BY is_night DESC;
