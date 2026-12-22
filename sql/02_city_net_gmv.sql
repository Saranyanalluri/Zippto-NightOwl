WITH city_totals AS (
    SELECT city, SUM(gmv_paise) AS gross_gmv_paise,
           SUM(refund_total_paise) AS refunded_gmv_paise,
           SUM(gmv_paise - refund_total_paise) AS net_gmv_paise
    FROM launch_delivered_orders
    GROUP BY city
)
SELECT city AS label, net_gmv_paise AS numerator, NULL AS denominator,
       net_gmv_paise / 100.0 AS answer,
       DENSE_RANK() OVER (ORDER BY net_gmv_paise DESC) AS city_rank,
       gross_gmv_paise, refunded_gmv_paise
FROM city_totals
ORDER BY city_rank, city;
