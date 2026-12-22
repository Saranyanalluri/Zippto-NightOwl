# Dataset inventory

All paths below point to the supplied files. Sizes are exact bytes. CSV row counts exclude the header and include every raw record. CSV and JSON types are inferred from the supplied values and documented in the [data dictionary](DATA_DICTIONARY.md).

| Dataset file | Bytes | Rows × columns or structure | Date and time coverage |
| --- | ---: | --- | --- |
| [orders.csv](../zippto_night_owl_v1.1/orders.csv) | 36,922,116 | 340,249 × 15 | All raw rows in IST from 2026-08-03 06:00:31 to 2026-11-23 05:03:47. Raw delivered rows end 2026-11-22 23:59:33 IST. Source-specific ranges below. |
| [customers.csv](../zippto_night_owl_v1.1/customers.csv) | 1,172,579 | 42,000 × 3 | `signup_date` from 2025-06-30 to 2026-08-03 |
| [experiment_assignment.csv](../zippto_night_owl_v1.1/experiment_assignment.csv) | 1,260,629 | 42,000 × 3 | `assigned_at` is 2026-09-28 for every row |
| [stores.csv](../zippto_night_owl_v1.1/stores.csv) | 628 | 28 × 3 | No date field |
| [riders.csv](../zippto_night_owl_v1.1/riders.csv) | 4,094 | 240 × 2 | No date field |
| [cost_rider_by_hour.csv](../zippto_night_owl_v1.1/cost_rider_by_hour.csv) | 208 | 24 × 2 | Hours 0–23. No date field. |
| [cost_sheet.json](../zippto_night_owl_v1.1/cost_sheet.json) | 324 | 1 object, 4 keys (3 numbers, 1 string) | No date field. Notes establish a launch-relative rule. |
| [README.md](../zippto_night_owl_v1.1/README.md) | 810 | Markdown documentation | Describes 16 weeks from 2026-08-03 |
| [questions.md](../zippto_night_owl_v1.1/questions.md) | 1,811 | Markdown definitions and 12 questions | Launch cutoff 2026-09-28 00:00 IST |

Raw `app` timestamps in IST span 2026-08-03 06:00:31 to 2026-11-23 04:33:26. Raw `legacy_pos` timestamps in UTC span 2026-08-03 00:30:34Z to 2026-11-22 23:33:47Z. Raw refund events in IST span 2026-08-03 13:11:41 to 2026-11-23 05:03:47. These ranges describe the source, including raw repeated rows where applicable.

The top-level [Core requirements.txt](../Core%20requirements.txt) is 1,159 bytes. The top-level [The 12 business questions.txt](../The%2012%20business%20questions.txt) is 1,220 bytes. Both are UTF-8 briefs and were read in full.

## SHA-256 baselines

Hashes were taken on original bytes before profiling and rechecked after documenting P0. These establish local integrity. No publisher checksum manifest or v1 files were supplied for external comparison.

| File | SHA-256 |
| --- | --- |
| orders.csv | `edc4f4fe34450a0651fdc2e34a60a2aca5d440c7de36e5461391f58b191b643a` |
| customers.csv | `27f8a912c85715843d158ba13d9fd1bff4f69c5de262e88b216a5da3da02323a` |
| experiment_assignment.csv | `93f293de82d980d78f0d2a9793a25604db3c3939819ba5575467c3433e50a721` |
| stores.csv | `1cb786716e2d85a68eefa7f1b2af90df827f821b33f6dbe6423703759534adfc` |
| riders.csv | `08f1467ad0ae74ebe0b993a83b5646badde1343a4dbf73bbf1af531f36f2bfa9` |
| cost_rider_by_hour.csv | `4f8ba6517b8b0ee5b9c973fd2251528237cc6de68f49ccd79a35f2b010ec9340` |
| cost_sheet.json | `fc6edd8559a59e517c8d1db386a632f9e3e6b2519b9c3c671a541ebe90a920e7` |
| README.md | `a26302af0458a483b89f3dcfd8d970adb097de0d5f43f3168236ec2bae2c2107` |
| questions.md | `182127572eda790da460d73f006decd3d777f2bfa7633bf92853fa56c13bb916` |
| Core requirements.txt | `914cd68ca352758986d7b1157370ecd6d304b4e741b7eeecd52710d6a93b1795` |
| The 12 business questions.txt | `d82fa3abc1d4f824a0900dc247b4dca7cb531c9a826e80f3b9a6787160510686` |
