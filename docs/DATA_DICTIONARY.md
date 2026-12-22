# Data dictionary

The CSVs have headers and valid record widths. The following are logical types observed or recommended for parsing. IDs remain strings, currency uses exact decimals, and raw timestamp text is retained alongside parsed values. The only blank CSV fields are listed below.

## Orders

`orders.csv` contains delivered placements, cancellations, separate refund events and repeated raw representations.

| Field | Type | Meaning and observations |
| --- | --- | --- |
| `order_id` | VARCHAR | Raw event ID, repeated up to twice. Regular placements use `O` plus seven digits, tests use `T` plus seven digits, and refund IDs end in `-R`. |
| `customer_id` | VARCHAR | Customer reference. See exceptions below. |
| `store_id` | VARCHAR | Store reference. |
| `rider_id` | VARCHAR | Rider reference. |
| `city` | VARCHAR | Raw order city, with observed aliases and trailing whitespace. |
| `created_at` | VARCHAR → timestamp | Placement time on order records and event time on refunds. See source formats below. |
| `source_system` | VARCHAR | `app` or `legacy_pos`, consistently associated with timestamp format. |
| `status` | VARCHAR | `DELIVERED`, `CANCELLED` or `REFUNDED`. |
| `gmv` | DECIMAL, scale 2 | INR. Positive for placements, negative for refund events. |
| `discount` | DECIMAL, scale 2 | INR. Zero or positive on placements and zero on refunds. |
| `delivery_fee` | DECIMAL, scale 2 | INR. Recorded fee, zero or positive on placements and zero on refunds. |
| `promo_code` | Nullable VARCHAR | `NIGHT15` or `SAVE15` when populated. Blank in 280,899 raw records. Promo code and assigned group are separate fields in the data model. |
| `promised_minutes` | INTEGER | Positive service promise in minutes. Present on every row. |
| `delivered_minutes` | Nullable DECIMAL, scale 1 | Observed delivery minutes. Present on raw delivered rows and blank on all canceled and refund rows, 18,921 blanks in total. |
| `is_test` | BOOLEAN | Raw literals `True` and `False`. Use the explicit flag for test exclusion. |

## Dimensions, assignments and costs

| File | Fields and logical types | Keys and detail |
| --- | --- | --- |
| `customers.csv` | `customer_id` VARCHAR, `city` VARCHAR, `signup_date` DATE | Primary key `customer_id`. City is the customer dimension attribute. Date is `YYYY-MM-DD`. |
| `stores.csv` | `store_id` VARCHAR, `city` VARCHAR, `night_enabled` BOOLEAN | Primary key `store_id`. Seven stores per city, four enabled and three disabled in each. The flag has no effective date history. |
| `riders.csv` | `rider_id` VARCHAR, `city` VARCHAR | Primary key `rider_id`. 60 riders per city. The file has no individual cost or pay field. |
| `experiment_assignment.csv` | `customer_id` VARCHAR, `experiment_group` VARCHAR, `assigned_at` DATE | Primary key and FK `customer_id` to customers. The assignment date is day precision. Arms are `free_delivery` and `control`. |
| `cost_rider_by_hour.csv` | `hour` INTEGER, `rider_cost_per_order` DECIMAL, scale 2 | Primary key `hour`. Complete 0–23 lookup. Use IST placement hour. |
| `cost_sheet.json` | `gross_margin_on_goods` number 0.22, `packaging_cost_per_order` number 7.0, `night_store_cost_per_store_per_night_inr` number 2300.0, `notes` string | Single global configuration object. The notes define net revenue and the fixed store charge. |

## Relationships and data quality

- Many order events map to one store and one rider. There are no missing or unmatched raw store or rider references.
- Many order events map to one customer and optionally to that customer's one assignment. One unmatched customer ID appears across 917 raw test rows (886 delivered and 31 canceled). There were zero unmatched customer references among non-test rows.
- The customer and assignment key sets match exactly. All 42,000 customers have one assignment dated 2026-09-28 and were signed up by that date. The assignment population is 21,098 free-delivery and 20,902 control. Since there is no other eligibility field, use these assigned populations for Q12, retaining users with zero night orders.
- Repeated raw event IDs have a single status. Repeated representations are exact matches or differ in the raw city and/or in the timestamp and source pair. For every repeated ID, the IST instants agree. Use `order_id` as a candidate event key after validating field equivalence. Preserve refund events separately from delivered placements.
- Canonical order city labels reconcile with the joined store for all raw rows. Store, rider and matched customer city attributes agree throughout this extract.

| Canonical city | Observed raw labels shown as quoted strings |
| --- | --- |
| Bengaluru | `"Bengaluru"`, `"Bangalore"`, `"BLR"`, `"bengaluru "` |
| Gurugram | `"Gurugram"`, `"Gurgaon"`, `"gurugram"` |
| Hyderabad | `"Hyderabad"`, `"Hyd"`, `"hyderabad "` |
| Mumbai | `"Mumbai"`, `"Bombay"`, `"mumbai"` |

### Refund key evidence

The brief says refunds link by `order_id`. There are zero exact refund-to-delivered ID matches, including after trimming and case folding. Removing the terminal `-R` from each of the 10,005 distinct refund IDs finds a delivered parent ID in every case. Candidate pairs agree on customer, store, rider and test flag. The refund event timestamp is exactly six hours after parent placement in IST. By distinct refund ID, 9,939 amounts are smaller than the corresponding original GMV and 66 equal it. Some refund IDs have two raw representations. The suffix relationship is a supported data interpretation and should be disclosed in downstream work.

## Time and financial rules

- `legacy_pos` uses `YYYY-MM-DDTHH:MM:SSZ` (UTC). Convert to `Asia/Kolkata` before extracting local date or hour. `app` uses `YYYY-MM-DD HH:MM:SS` and already represents IST. These source-format pairings held across the full file.
- Launch begins at **2026-09-28 00:00:00 IST**, equivalent to **2026-09-27 18:30:00Z**. It is week 9 of the supplied window. Use placement time to classify night, with proposed half-open window `[00:00, 04:00)`.
- Gross GMV comes from delivered orders before discounts. Net GMV subtracts refund magnitude. With signed negative refund GMV, add the linked refund values once. AOV is gross GMV divided by delivered order count. Refund rate is linked refund magnitude divided by gross GMV.
- The cost sheet defines net revenue as **0.22 × (GMV − discount) + delivery fee**. Use the recorded discount and fee. Packaging costs **₹7 per order**. The rider lookup charges **₹58** at hours 00–03, **₹42** at 04–05 and 22–23, and **₹34** at 06–21.
- Contribution equals net revenue minus rider cost, packaging and eligible fixed night store cost. Charge **₹2,300 per night-enabled store per night**, starting at launch. For active store-nights the charge is spread over their eligible orders. For every empty eligible store-night, retain the full charge in the relevant aggregate night margin numerator and add zero to its delivered-order denominator. Day contribution has no night operating charge. See [assumptions](ASSUMPTIONS.md) for margin, aggregation and attribution decisions.
