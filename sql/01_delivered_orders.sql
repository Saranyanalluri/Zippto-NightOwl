SELECT 'all 16 weeks' AS label,
       COUNT(*) AS numerator,
       NULL AS denominator,
       COUNT(*) AS answer
FROM delivered_orders
WHERE ist_timestamp >= '2026-08-03 00:00:00'
  AND ist_timestamp < '2026-11-23 00:00:00';
