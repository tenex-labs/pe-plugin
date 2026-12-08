# The driver bridge — formulas, signs and traps

Load this at Steps 4–6, before computing anything.

The calculations, verbatim:

```
Variance $ = actual − budget (and actual − prior year); variance % = variance $ ÷ |budget|.
Flag rule: |variance %| above threshold and |variance $| above the $ floor.
Revenue bridge: volume effect = (actual units − budget units) × budget price;
  price effect = (actual price − budget price) × actual units; mix = residual.
Cost lines: rate effect = (actual cost % of revenue − budget cost %) × actual revenue;
  volume effect = remainder.
Driver rank = |$ impact on gross profit|, largest first. Gross margin % = gross profit ÷ revenue.
```

Every value is computed in code and printed from the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).
The code is `scripts/variance.py`
([variance-script.md](variance-script.md)); the formulas below are what it
implements, not a recipe for computing by hand. The
`formula` field on each driver carries the formula text exactly as the contract
lists it: `(actual units − budget units) × budget price`, `(actual price −
budget price) × actual units`, `residual`, `(actual cost % of revenue − budget
cost %) × actual revenue`, `remainder`.

---

## The flag rule, as written

- **Both tests, every time.** |variance %| above `materiality.variance_pct` and
  |variance $| above `materiality.dollar_floor`. One without the other is not a
  flag.
- **Several tests (config v1.4).** When
  `portco.policies.exception_materiality` is a list, every test whose
  `period` matches the run and whose `dimension` is the run's grain or
  `consolidated` is applied, each with its own `combine` (`both` when not
  set). A line is flagged when any applied test flags it, and `flagged_by`
  names the test(s). With the older `portco.materiality` fields set and no
  list, the single both-tests rule above runs exactly as before.
- **Never tightened, never loosened.** A threshold is not adjusted to shorten or
  lengthen the list.
- **Variance % needs a non-zero comparator.** Budget of zero (or prior year of
  zero) leaves variance % not measured. The line is listed as not tested on the
  % rule, with its variance $ shown.
- **Currency.** The $ floor carries a currency. A unit in another currency is
  tested on its variance translated at the period-average rate the user
  supplied, printed beside the line with the rate; with no rate supplied its
  $ test is not run: unpriced, not converted. Its variances are shown in its
  own currency either way.

## Signs

`Variance $ = actual − budget` on every line. On a revenue line a positive
variance helps gross profit; on a cost line a positive variance (spend over
budget) hurts it.

| Driver | Effect computed | Gross-profit impact |
|---|---|---|
| `revenue_volume` | (actual units − budget units) × budget price | Same sign as the effect |
| `revenue_price` | (actual price − budget price) × actual units | Same sign |
| `revenue_mix` | revenue variance − volume − price | Same sign |
| `cost_rate` | (actual cost % of revenue − budget cost %) × actual revenue | Opposite sign |
| `cost_volume` | cost variance − rate effect | Opposite sign |

**The check.** A unit's drivers sum to the gross-profit variance vs. budget of
its decomposed lines: their revenue variance − their cost variance. The figures
block prints both and the difference, which is zero when the bridge is complete,
and prints the gross-profit variance of lines not decomposed as its own row. In the contract's worked
example: −334,000 − 200,000 + 174,000 − 90,000 + 0 = −450,000.

## Units and price

**Not in the config or the ERP pull; asked at run time.** Ask for actual and budget
units and price per unit, for the period. Cite them "supplied in chat, <date>."
Without them:

- `bridge_status: not computed: units and price not supplied`.
- No volume, price or mix driver. The cost drivers still compute, because they
  need only revenue and cost.
- The commentary says the revenue bridge was not computed. It never ranks the
  cost drivers as if they were the whole story.

Units in one measure for actuals and another for budget are not converted on a
factor nobody supplied: `bridge_status: not computed: unit measures conflict`,
and the conflict is named.

## Scope of the decomposition

- **Against budget.** The formulas use budget units, prices and cost %. Prior-year
  variances are computed and flagged, but not decomposed.
- **Within gross profit.** The rank is by gross-profit impact, so the lines
  decomposed are revenue and cost of revenue. A flagged operating-expense line
  is shown with its variance and left unranked.
- **Only flagged lines are decomposed.** "Decomposes material variances."

## Gross margin %

`gross profit ÷ revenue`, for actual, budget and prior year. Revenue of zero, or
a comparator not loaded, leaves that margin not measured; never 0%.
