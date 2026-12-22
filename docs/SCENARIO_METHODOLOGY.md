# P8 profitability and scenario methodology

Regenerate the local reports and analytical tables with:

```powershell
python scripts/run_profitability.py
```

Use `--config path/to/scenarios.json` to replace scenario settings and `--output-dir path/to/reports` for a separate run. The default configuration is recorded in [profitability_results.json](../reports/profitability_results.json). P8 reads the validated P3 financial SQLite database, P2 experiment assignments, P6 experiment results and P7 customer segments. It verifies the original hashes and protects the canonical databases and published P4 answers. It adds no dependencies.

## Observed inputs and units

- Use canonical delivered nights since launch, in the half-open IST window 28 September through 23 November 2026, with P3's [four refund treatments](FINANCIAL_METHODOLOGY.md). Observed currency and counts stay in integer paise and q4 (₹0.0001). Ratios and projections use Decimal arithmetic. The order-hour view covers hours 00–03 and carries variable contribution. All overhead comes from the ledger, with exactly one charge per eligible store and date, including empty store-nights if they occur.
- Gross AOV is gross GMV over delivered night orders. Net GMV subtracts parent-attributed refunds. The bridge starts at 22% of gross GMV, deducts the merchandise-revenue cost of recorded discounts, adds recorded fees, applies the scenario-specific refund adjustment, then deducts rider, packaging and fixed costs.
- Profitability stability uses the count of positive, negative and zero observed store-nights, exact weekly sums and the population standard deviation of historical store-night contribution. A store with losses in every observed week is labeled persistent in this study period. Gross-loss concentration divides a losing store's absolute contribution by total gross losses across losing stores, before credits from profitable stores. Weekend means Saturday and Sunday.

## Break-even equations

Let N be observed orders, V contribution before fixed costs, F fixed costs, and g the maximum of zero and F − V. For positive observed V/N, continuous volume break-even is F/(V/N). Divide by eligible store-nights for a blended nightly target. Ceil the total order count once at the reporting grain, then subtract observed volume, flooring the addition at zero. Growth uses this integer increment. The code separately verifies that the exact rational marginal contribution at the threshold covers F and at the preceding order falls short.

At fixed volume, required variable contribution per order is F/N. The required incremental net delivery fee is g/N with full retention and no fee-remittance cost. Additional AOV is g/(0.22 × N) with constant recorded discount and refund amounts per order. Required fixed and rider savings each equal g if that lever operates alone. Their percentages use the respective expense bases. A reduction above 100% is explicitly infeasible by itself. With no observed orders, per-order requirements are undefined. If variable contribution is nonpositive and there is fixed cost, no finite volume increase at the observed economics breaks even. Zero orders and zero fixed costs can break even at zero volume.

These thresholds isolate levers. They quantify the size of a change needed under the stated assumptions. Each of the four P3 refund treatments is assessed independently for the network, each city and each store.

## Configurable operational scenarios

The scenario engine exposes `Scenario` and `simulate` in `scripts/profitability_model.py`. For operational replay, apply volume expansion and demand shock to all order-level amounts, then multiply by pricing retention. Basket growth increases gross value and captures 22% of incremental gross value in merchandise revenue. Discounts, rider and packaging unit quantities and parent-linked refund amounts per order stay fixed unless a lever changes them. Rider efficiency multiplies observed rider cost. Variable-cost shocks affect rider and packaging. Fixed cost reductions apply once to the total fixed ledger.

For an incremental fee p, pricing retention is the greater of zero and 1 − s × p, where s is a positive proportional demand loss per INR. The central slope divides the P6 relative reduction from free delivery to paid control by the average recorded fee on paid-control night orders. That retrospective contrast informs scale only. It provides limited evidence about a uniform fee increase on the observed mix, a local derivative or a full elasticity curve. Low and high slopes scale that anchor. Positive fee options always impose some demand reduction. Fees apply to retained demand only, with no additional modeled payment charge.

| JSON key | Meaning and default |
| --- | --- |
| `volume_growth`, `aov_growth`, `fixed_reduction`, `rider_reduction`, `fee_inr` | Lists of tested levels. Defaults match the requested grid. Rates use decimal fractions and fees INR. |
| `price_response_multipliers` | Object with `low`, `anchor`, `high`, default 0.5, 1 and 1.75 times the experimentally informed reference slope. |
| `demand_shocks`, `cost_shocks` | Fractional disturbances to traffic or variable costs, default −10%, 0 and +10%. Zero is included for the reference. Observed weekly outcomes are reported separately as historical variability. |
| `combined` | Named objects carrying `volume_growth`, `aov_growth`, `fixed_reduction`, `rider_reduction`, and/or `fee_inr`. The defaults define a modest bundle and an efficiency bundle. |
| `target_response_multipliers` | Bounds on transfer of average treatment effects to the removed-offer group, default 0.5, 1 and 1.5. |
| `avoidability`, `recapture` | Avoidable fixed cost fractions and named `none`, `limited`, `higher` pairs for night and day recapture, respectively. Zero and 50% are explicit comparison points. Defaults are 0/50/100% avoidability and recapture pairs (0,0), (0.15,0.15) and (0.30,0.30). |
| `city_keep_count`, `store_keep_count`, `weekdays_to_drop` | Restrict early-ranked policies to two cities, eight stores and five minus two weekdays by default. |
| `decision` | Overrides individual thresholds of the training classification rule below. |

The targeted replay applies a P7 pre-launch-only rule: keep the offer for users in the previously frequent segment within the existing free-delivery assignment. Controls retain current terms. The transfer estimate replaces the expected per-assigned-user contribution and order volume of removed offers using the observed average night contrast. Response multipliers stress this transfer. It assumes average effects transport to the selected group without separate subgroup evidence. P6 all-orders contribution deltas appear separately as a broader exploratory check, with its interval rescaled as a policy sensitivity. Adding them to the night replay would count night effects twice. Buyer retention while the offer was active provides no post-removal observation.

## Selective operating replay and decision rule

Weeks 1–4 (through 25 October) rank cities, stores and weekdays on primary contribution per eligible store-night. Candidate policies retain the top cities or stores, remove the worst weekdays (Monday to Friday) while leaving weekends, retain all nights, or suspend all. Freeze the memberships, then replay weeks 5–8 without reselection. The holdout supplies observed variable economics and recapture templates. The closure interventions themselves are hypothetical.

Closed store-nights lose their observed orders and variable contribution. Only the configured avoidable fraction of their fixed costs is saved. Commitment costs persist in the projection. Recapture shares represent disjoint parts of removed demand, with the rest dropped from modeled channels. Night recapture is allowed only if a retained store in the same city was open on the date, using held-out unit economics of the retained city footprint. The daytime component uses held-out daytime city unit economics and assumes extra daytime capacity without further fixed costs. Only incremental recapture earns additional daytime contribution. Actual recapture, future cost flexibility and post-closure substitution are unknown. All selective deltas subtract their matched retain-all baseline under the same cost and demand stresses. Full closure remains a hypothetical benchmark.

The ordered training rule is:

1. Continue when observed contribution is nonnegative and at least 60% of nights are profitable.
2. Optimize when contribution is negative and modeled break-even requires at most 20% volume growth or ₹15 extra fee per order before demand changes.
3. Consider temporary suspension when contribution is negative, profitable nights are at most 25%, and break-even requires at least 35% growth and ₹35 extra fee per order, treating an unidentified threshold as severe.
4. Otherwise, use a controlled pilot.

Apply the unchanged rule on holdout data to show agreement or instability. Use the thresholds to screen candidates for monitoring and contract review. Causal effects from closure remain unknown. The ranked recommendations prioritize testing and financial diligence. The monitoring periods are proposed study designs. P6's pointwise economics and P7's persistence evidence do not establish future demand under different prices, costs or service availability.

## Outputs

- City, store, week and hour CSVs expose exact observed monetary fields and all refund variants. Store rows include all days and separate weekday/weekend subsets, so filter on `day_group` before aggregating. Weekly and hourly tables include distinct `grain` levels. Summing multiple grains would duplicate amounts.
- Break-even and scenario CSVs expose model parameters, financial units, scope and interpretation. `projected_night_contribution_q4` excludes recaptured daytime contribution. `channel_contribution_q4` adds only the modeled incremental daytime amount for closure. Decimal scenario amounts represent mathematical expectations, including fractional orders.
- The decision matrix contains frozen training classifications and their holdout cross-check. The JSON contains exact waterfall fields and all 896 ledger rows for later use. P8 stops before dashboard implementation.
