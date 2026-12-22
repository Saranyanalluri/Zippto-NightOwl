# P6 experiment readout

Assignment-based intention-to-treat over 28 September through 22 November 2026 IST. The primary endpoint is delivered night orders per assigned user. See [experiment methodology](../docs/EXPERIMENT_METHODOLOGY.md) for estimands, precision, units and limitations.

## Assignment integrity and baseline balance

| Arm | Assigned | Night orders | Zero night orders (users) | Zero post-launch orders (users) | Night orders with recorded fee | Night orders with zero fee |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| free_delivery | 21,098 | 15,754 | 16,556 | 2,216 | 0 | 15,754 |
| control | 20,902 | 13,589 | 16,476 | 2,204 | 13,589 | 0 |

Assignment and customer keys are unique and cover the same population. The recorded assignment date is 28 September 2026 for every user. Fee checks cover observed deliveries. User exposure and the allocation mechanism are unavailable.

The supplied materials give no allocation ratio. Under an explicitly hypothetical 50:50 split, Pearson χ²(1) = 0.9147, p = 0.3389 (exact binomial p = 0.3413). This diagnostic cannot validate the assignment mechanism. The largest absolute pre-treatment standardized mean difference was 0.0306 (pre_any_order). See [baseline balance](experiment_balance.csv) for all checked covariates.

## Primary endpoint

| Arm | Mean night orders per assigned user | User-level sample variance |
| --- | ---: | ---: |
| Free delivery | 0.746706 | 2.671868 |
| Control | 0.650129 | 2.125372 |

Welch difference **+0.09658** orders per user (SE 0.01511, 95% CI [0.06696, 0.12619], two-sided p = 1.66098e-10). Relative lift **14.85%** (95% log-ratio delta CI [10.09%, 19.83%]). The treatment-population estimate is **+2,037.6** night orders (95% CI [1,412.7, 2,662.4]), conditional on the assignment assumptions. Counts and exact lift match Q12.

The user-level bootstrap used 20,000 replicates with seed 20260928 and batches of 512. Percentile 95% CI for the difference was [0.06723, 0.12637] and for lift [10.12%, 19.86%]. A separate SciPy test and standard-library moment calculations agreed with the primary analytic result.

## Secondary outcomes

Welch 95% intervals are pointwise. Holm p-values adjust the 12 secondary tests as one family. The separate SciPy test API verified all 12 intervals and p-values. Conversion and repeat effects below are percentage points. Financial and frequency measures use the full assigned population.

| Measure | Free delivery mean | Control mean | Effect | 95% CI | Holm p |
| --- | ---: | ---: | ---: | ---: | ---: |
| night conversion (pp) | 21.5281% | 21.1750% | +0.3531 | [-0.4307, 1.1369] | 1 |
| night repeat probability (pp) | 18.9686% | 17.6299% | +1.3387 | [0.5993, 2.0782] | 0.002716 |
| day orders (orders/assigned user) | 3.4539 | 3.4213 | +0.0326 | [-0.0260, 0.0912] | 1 |
| total orders (orders/assigned user) | 4.2006 | 4.0714 | +0.1292 | [0.0635, 0.1949] | 0.001155 |
| gross gmv (INR/assigned user) | 2,346.4252 | 2,272.4585 | +73.9667 | [35.9851, 111.9482] | 0.001217 |
| net gmv (INR/assigned user) | 2,300.9463 | 2,228.2872 | +72.6590 | [35.3113, 110.0068] | 0.001217 |
| discounts (INR/assigned user) | 48.6297 | 47.1341 | +1.4957 | [0.2526, 2.7388] | 0.1102 |
| delivery fees (INR/assigned user) | 51.8089 | 67.5727 | -15.7638 | [-16.7710, -14.7566] | 3.23e-203 |
| refunds (INR/assigned user) | 45.4789 | 44.1712 | +1.3076 | [-1.5426, 4.1579] | 1 |
| primary net revenue (INR/assigned user) | 557.3239 | 557.1441 | +0.1798 | [-8.9271, 9.2868] | 1 |
| variable costs (INR/assigned user) | 192.9533 | 185.3084 | +7.6449 | [4.5262, 10.7636] | 1.711e-05 |
| primary contribution (INR/assigned user) | 364.3706 | 371.8357 | -7.4650 | [-13.7721, -1.1580] | 0.1102 |

## Cannibalization and incremental economics

Effects below are per-user differences multiplied by the actual free-delivery assignment count. Night plus day increments equal total increments. The day contrast assesses aggregate displacement and cannot track substitution by an individual order.

| Outcome | Treatment-population increment | Pointwise 95% CI |
| --- | ---: | ---: |
| night orders | +2,037.57 | [1,412.72, 2,662.43] |
| day orders | +688.43 | [-548.07, 1,924.92] |
| total orders | +2,726.00 | [1,340.32, 4,111.68] |
| gross gmv | ₹+1,560,549.04 | [759,214.16, 2,361,883.92] |
| net gmv | ₹+1,532,960.29 | [744,997.29, 2,320,923.30] |
| delivery fees | ₹-332,584.25 | [-353,833.54, -311,334.96] |
| variable costs | ₹+161,291.55 | [95,493.69, 227,089.40] |
| primary net revenue | ₹+3,794.35 | [-188,343.85, 195,932.54] |
| primary contribution | ₹-157,497.20 | [-290,563.88, -24,430.52] |
| goods margin refund contribution | ₹-163,566.72 | [-293,983.63, -33,149.82] |
| platform funded refund contribution | ₹-185,085.95 | [-316,819.58, -53,352.31] |
| goods margin refund as of end contribution | ₹-164,207.40 | [-294,650.54, -33,764.25] |

The total-order interval is positive. The day-order interval spans a decline and an increase, so the data allow some aggregate daytime displacement even with higher total volume.

| Cost or contribution ratio | INR per incremental night order | Delta 95% CI |
| --- | ---: | ---: |
| variable cost per incremental night order | +79.16 | [53.40, 104.92] |
| recorded fee shortfall per incremental night order | +163.23 | [108.85, 217.60] |
| variable cost plus fee shortfall per incremental night order | +242.38 | [182.21, 302.56] |
| primary contribution per incremental night order | -77.30 | [-151.66, -2.93] |

The estimated contribution sign is unchanged across refund scenarios. The pointwise interval includes zero under 0 of 4 scenarios. The primary contribution endpoint has a Holm-adjusted secondary p-value of 0.1102. The combined cost ratio is incremental variable cost plus the shortfall in recorded fees, divided by incremental night orders. The fee shortfall can reflect volume and mix as well as pricing. Net contribution already includes recorded fees.

Shared night-store overhead was ₹2,060,800.00 for 896 store-nights. It stays outside arm comparisons. The experiment estimates the free-delivery policy under existing operations. It does not estimate the economics of opening or closing the night service.

## Exploratory checks

Customer city is taken from the customer table for the assigned pre-launch signup population and assumes that its unversioned city is static. City intervals are pointwise and do not establish differences in response between cities.

| Customer city | Free delivery n | Control n | Night order effect per user | 95% CI |
| --- | ---: | ---: | ---: | ---: |
| Bengaluru | 7,255 | 7,119 | +0.07135 | [0.02079, 0.12190] |
| Gurugram | 3,729 | 3,798 | +0.13739 | [0.06651, 0.20828] |
| Hyderabad | 3,727 | 3,731 | +0.06750 | [-0.00166, 0.13667] |
| Mumbai | 6,387 | 6,254 | +0.11782 | [0.06362, 0.17202] |

Weekly assignment-based night-order effects ranged from -0.00002 to +0.02903 orders per user. The late-minus-early contrast (weeks 7–8 versus 1–2) was -0.02219 per user per week (95% CI [-0.02789, -0.01650]). It is an exploratory persistence check with no adjustment for calendar effects.

Night gross AOV (ratio of totals) was ₹475.54 for free delivery and ₹474.54 for control. The difference was ₹+0.99 with user-cluster delta CI [-4.21, 6.19]. It is sensitive to changes in order mix.

The pre-period precision check uses total pre-launch orders in a pooled-within-arm CUPED adjustment. Adjusted estimates and weekly and city details are in [experiment metrics](experiment_metrics.csv). Missing exposure logs, unknown allocation details, possible shared capacity effects, and the accounting assumptions limit interpretation. Exploratory and economic confidence intervals are pointwise.
