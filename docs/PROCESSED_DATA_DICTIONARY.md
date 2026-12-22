# Processed data dictionary

From the workspace root, regenerate all processed tables and the three reconciliation reports with one command.

```powershell
python scripts/clean_data.py
```

The command validates the original SHA-256 manifest, checks computed results against the P1 audit and writes staged outputs before replacing the prior files. [Processed SQLite database](../processed/night_owl.sqlite) contains the same ten tables as the matching Zstandard-compressed Parquet files in `processed/`. Use pandas or PyArrow for Parquet and SQLite for local executable SQL. The isolated official PyPI request did not return a DuckDB distribution. The bundled SQLite engine and preinstalled pandas and PyArrow were used.

## Tables and keys

| Table | Rows × columns | Unique key and source |
| --- | --- | --- |
| `delivered_orders` | 316,981 × 27 | `order_id`, canonical non-test delivered placement from orders |
| `refund_events` | 10,005 × 32 | `refund_event_id`, canonical non-test refund from orders, with its delivered parent |
| `cancellations` | 8,661 × 25 | `order_id`, canonical non-test cancellation from orders |
| `customers` | 42,000 × 4 | `customer_id`, `customers.csv` |
| `experiment_assignments` | 42,000 × 4 | `customer_id`, `experiment_assignment.csv` |
| `stores` | 28 × 4 | `store_id`, `stores.csv` |
| `riders` | 240 × 3 | `rider_id`, `riders.csv` |
| `hourly_rider_costs` | 24 × 3 | `hour`, `cost_rider_by_hour.csv` |
| `eligible_store_nights` | 896 × 3 | `(store_id, ist_date)`, from enabled stores crossed with the launch operating dates |
| `order_lineage` | 340,249 × 9 | `source_record`, one record for every input row in `orders.csv` |

IDs, city, category, date and timestamp representations are strings in Parquet and TEXT in SQLite. Dates use `YYYY-MM-DD`. IST timestamps use `YYYY-MM-DD HH:MM:SS` wall time in `Asia/Kolkata`, with the timezone stated by the column name. Booleans are Boolean in Parquet and 0/1 INTEGER in SQLite. Money uses signed integer paise in both formats. Divide integer paise by 100 using decimal or display formatting to express rupees.

## Orders, cancellations and refunds

| Field | Type | Definition |
| --- | --- | --- |
| `order_id` or `refund_event_id` | Text | Original event ID. Refund IDs keep their suffix. |
| `customer_id`, `store_id`, `rider_id` | Text | Validated references to the matching dimensions. |
| `source_record` | Integer | One-based CSV record ordinal including the header. First data record is 2. |
| `status`, `is_test` | Text, Boolean | Validated source status and test flag. The three canonical event tables contain only non-test records. |
| `city`, `raw_city` | Text | Canonical lookup value and the selected raw spelling, including any source whitespace. |
| `raw_timestamp`, `raw_timezone`, `source_system` | Text | Selected raw timestamp and its verified timezone family and source. |
| `utc_date_rollover` | Boolean | Conversion from a raw UTC timestamp changed the calendar date. |
| `ist_timestamp`, `ist_date`, `ist_hour` | Text, Text, Integer | Converted local timestamp and its date and hour. On refund records these describe the refund event. |
| `is_night` | Boolean | Local hour 00 through 03. Midnight is included and 04:00 is day. Refund values describe event-time band. |
| `is_post_launch` | Boolean | Local timestamp is on or after 2026-09-28 00:00 IST. The preserved placement window ends before 2026-11-23 00:00 IST. |
| `gmv_paise`, `discount_paise`, `delivery_fee_paise` | Integer | Separate recorded values. Refund rows have signed negative GMV and zero discount and fee. |
| `promo_code` | Nullable text | Validated recorded promo code. Blank input becomes NULL. |
| `promised_minutes` | Integer | Positive promised duration. |
| `delivered_tenths_minute`, `is_on_time` | Nullable integer, nullable Boolean | Actual duration in tenths of a minute, with on-time true when actual duration is at or below promise. Both fields are NULL for cancellations and refunds. |
| `refund_event_count`, `refund_total_paise` | Integer | Delivered orders only. Count and total positive refund magnitude from distinct linked events. Both are zero without a refund. |
| `parent_order_id`, `parent_source_record` | Text, Integer | Refunds only. Validated parent ID and its selected CSV record, linked to `delivered_orders.order_id`. |
| `parent_ist_timestamp`, `parent_is_post_launch` | Text, Boolean | Refunds only. Parent placement clock and launch flag preserved independently of the event. |
| `parent_gmv_paise`, `refund_amount_paise` | Integer | Refunds only. Original gross parent amount and positive magnitude of this event. |
| `cross_launch_refund` | Boolean | Refunds only. Parent placement predates launch and the event is on or after launch. |

The suffix rule is limited to the observed refund ID format. The generic refund join and rollup support multiple distinct events per parent when explicit parent keys are available. All supplied linked events are retained, including the 33 cross-launch events and the events after the placement window. No contribution margin accounting rule or refund reporting cutoff was applied.

## Dimensions, calendar and lineage

- `customers` has `customer_id`, normalized `city`, date-only `signup_date` and integer `source_record`.
- `experiment_assignments` has `customer_id`, `experiment_group` (`control` or `free_delivery`), date-only `assigned_at` and integer `source_record`. It includes customers without order events.
- `stores` has `store_id`, normalized `city`, Boolean `night_enabled` and integer `source_record`. `riders` has `rider_id`, normalized `city` and integer `source_record`.
- `hourly_rider_costs` has integer `hour` from 0 to 23, `rider_cost_per_order_paise` and `source_record`. Use the local placement hour for subsequent cost analysis.
- `eligible_store_nights` has `store_id`, canonical `city` and `ist_date` from 2026-09-28 through 2026-11-22. It is independent of orders and defines eligibility even when activity is absent. Left join order activity at the same store-date grain when needed.
- `order_lineage` has `source_record`, `order_id`, `status`, `is_test`, `raw_timezone`, `utc_date_rollover`, `city_normalized`, `selected_source_record` and `outcome`. It links back to the immutable original CSV for raw fields. `selected_source_record` identifies the earliest equivalent row, including for test events that are excluded from the canonical tables. Outcomes are `exact_duplicate`, `equivalent_duplicate`, `test_excluded`, `delivered`, `cancelled` and `refund`. The duplicate outcomes take precedence over test exclusion.

Only observed alias, timestamp, type and optional-field normalization is performed. Required-field errors and unresolved duplicate conflicts stop the build before publication. SQLite unique indexes enforce table-key uniqueness. The [reconciliation report](../reports/CLEANING_REPORT.md) records validated joins and totals.
