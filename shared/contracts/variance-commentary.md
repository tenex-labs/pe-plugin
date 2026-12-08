# Contract: the variance commentary

**Emitted by** `variance-drivers`
**Consumed by** `board-pack-builder`, for the board-pack narrative
**Contract version** 1.4

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

variance-drivers hands day-10 variance commentary to board-pack-builder, and
board-pack-builder's narrative draws on that commentary. The commentary is written for a different reader
first: each site's GM or RM. So the payload carries the commentary **and the
figures behind it**, unit by unit, because the board pack must be able to quote
a driver's dollar impact from the same computation that ranked it, per
[../computed-figures.md](../computed-figures.md). A narrative that re-derives
"volume cost us $200K" from prose is the failure that file exists to stop.

**The grain is site or entity.** Each unit says which it is.

**It has to survive a missing bridge.** The revenue bridge needs units and
price by site, an input asked for at run time. Without
them, volume, price and mix are not computed, and the drivers list holds only
what could be. The payload says so per unit, rather than ranking the drivers it
had as if they were all the drivers there were.

**Every unit appears, flagged or not.** A site with nothing past both
thresholds is a result: "Checked, nothing wrong." Leaving it out reads as not
checked.

---

## Fields

### Scope

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.4"`. A `"1.3"` payload is read as is: it has no `materiality.tests` and no `flagged_by` |
| `portco` | string | Required | Rule 8 |
| `period` | `{period_id, start, end}` | Required | Rule 6 |
| `run_close_day` | integer | Required | Day-N the run used. The standard cadence is day 10; a different day is stated, not hidden |
| `grain` | enum | Required | `site` or `entity` |
| `materiality` | `{variance_pct, dollar_floor, currency, confirmed}` | Required | The thresholds used, copied from the config's approved exception materiality (`portco.policies.exception_materiality` `pct`, `amount`, `currency` as `variance_pct`, `dollar_floor`, `currency`; or the alias `portco.materiality`). `confirmed` (v1.3) is `true` when that policy is confirmed (its own `confirmed_by` and `confirmed_at`, or a `meta.field_confirmations` entry for `portco.materiality`), else `false`; with `false`, every flag is still computed and carries status `policy_pending`. v1.4, Degrades: `period_type` (`monthly` or `quarterly`) and `tests`, one row per materiality test that matched the run (`name`, `period`, `dimension`, `combine`, `applied`, `not_applied_reason`, `complete`, `missing`, `flag_status`), or null when the single older test was used. With `tests`, `variance_pct` and `dollar_floor` are the first applied test's, for display only |
| `sources` | list of `{name, system, via, as_of}` | Required | Actuals, budget, prior year; units and price where supplied. Rule 7 |
| `currency` | string | Required | Rule 5. The $ floor's currency; a unit's amounts are in it unless that unit's own `currency` differs |

### Per unit

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `units[].unit_id` / `unit_id_verbatim` | string | Required | Rule 4 |
| `units[].currency` | string | Required | Rule 5. The currency of this unit's amounts. A unit not in the top-level `currency` is tested against the $ floor on its variance translated at a supplied period-average rate, with the rate printed; with no rate it is unpriced, not converted and its lines sit in `untested_lines`. Its figures stay in its own currency and are never summed with other units |
| `units[].recipient` | `{name, role}` | Degrades | The GM or RM the commentary is for. Null when the config does not name one |
| `units[].flagged_lines` | list | Required | Present even when empty. Each: `gl_account`, `name`, `comparator` (`budget` or `prior_year`), `actual`, `comparator_value`, `variance_dollar`, `variance_pct`, and `status` (v1.3: `flagged`, or `policy_pending` when `materiality.confirmed` is `false`). Only lines past both thresholds, or, with `materiality.tests`, lines a test that applies flags. v1.4: `flagged_by`, the names of the tests that flagged the line, present when `materiality.tests` is |
| `units[].checked_nothing_wrong` | boolean | Required | `true` only when every line was tested and `flagged_lines` is empty; never `true` for a unit with an untested line |
| `units[].untested_lines` | list | Degrades | Lines the flag rule could not test (zero budget, or a currency with no rate to the $ floor), each with its reason. Not measured, never treated as passing |
| `units[].bridge_status` | enum | Required | `computed`, `not computed: units and price not supplied`, or `not computed: unit measures conflict` (units in one measure for actuals and another for budget, with no conversion supplied) |
| `units[].drivers` | list | Required | Present even when empty. Each: `rank`, `driver` (`revenue_volume`, `revenue_price`, `revenue_mix`, `cost_rate`, `cost_volume`), `line`, `gp_impact` (signed, $), `formula` (the skill's formula, verbatim). Ranked by absolute GP impact, largest first |
| `units[].gross_margin_pct` | `{actual, budget, prior_year}` | Degrades | Gross profit ÷ revenue |
| `units[].totals` | `{revenue, cogs, gross_profit}`, each `{actual, budget, prior_year}` | Optional | v1.3. Unit-level totals in the unit's currency, from the same ERP read as the lines. Lets `board-pack-builder` cite budget for the same period when its own ERP read has none. A comparator not read is null, not measured |
| `units[].commentary` | `{top_3_drivers, what_changed, needs_attention}` | Required | The draft text for the GM/RM. `top_3_drivers` names drivers from `drivers` by rank |
| `units[].commentary_state` | enum | Required | `draft` at emit |

---

## What is deliberately not on this contract

- **The board-pack narrative.** board-pack-builder writes it, on its own
  output, drawing on this. The producer cannot write the consumer's text.
- **Consolidated figures.** Variance-drivers reads actuals at GL level by site
  or entity from the ERP. The consolidated P&L is
  [consolidated-close.md](consolidated-close.md). Where the two disagree, that is
  a finding for the board pack's open questions, not something either contract
  reconciles.

---

## Worked example

August, day 10. One site flagged with a full bridge; one site checked with
nothing past both thresholds.

```yaml
contract: variance-commentary
contract_version: "1.4"
portco: "Example Co"
period: {period_id: FY26-P08, start: 2026-08-01, end: 2026-08-31}
run_close_day: 10
grain: site
materiality: {variance_pct: 0.05, dollar_floor: 50000, currency: USD, confirmed: true}
currency: USD
sources:
  - {name: actuals, system: netsuite, via: connector, as_of: 2026-09-10T06:05:00-06:00}
  - {name: budget, system: netsuite, via: connector, as_of: 2026-09-10T06:05:00-06:00}
  - {name: prior year, system: netsuite, via: connector, as_of: 2026-09-10T06:05:00-06:00}
  - {name: units and price by site, system: "supplied in chat, 2026-09-10", via: chat, as_of: 2026-09-10}

units:
  - unit_id: SITE-DEN
    unit_id_verbatim: "Denver"
    currency: USD
    recipient: {name: "Site GM", role: GM}
    flagged_lines:
      - {gl_account: "4000", name: "Subscription revenue", comparator: budget, actual: 4210000, comparator_value: 4500000, variance_dollar: -290000, variance_pct: -0.0644, status: flagged}
      - {gl_account: "5000", name: "Cost of revenue", comparator: budget, actual: 2860000, comparator_value: 2700000, variance_dollar: 160000, variance_pct: 0.0593, status: flagged}
    checked_nothing_wrong: false
    bridge_status: computed
    drivers:
      - {rank: 1, driver: cost_rate, line: "Cost of revenue", gp_impact: -334000, formula: "(actual cost % of revenue − budget cost %) × actual revenue"}
      - {rank: 2, driver: revenue_volume, line: "Subscription revenue", gp_impact: -200000, formula: "(actual units − budget units) × budget price"}
      - {rank: 3, driver: cost_volume, line: "Cost of revenue", gp_impact: 174000, formula: "remainder"}
      - {rank: 4, driver: revenue_price, line: "Subscription revenue", gp_impact: -90000, formula: "(actual price − budget price) × actual units"}
      - {rank: 5, driver: revenue_mix, line: "Subscription revenue", gp_impact: 0, formula: "residual"}
    gross_margin_pct: {actual: 0.321, budget: 0.400, prior_year: null}
    totals:
      revenue: {actual: 4210000, budget: 4500000, prior_year: null}
      cogs: {actual: 2860000, budget: 2700000, prior_year: null}
      gross_profit: {actual: 1350000, budget: 1800000, prior_year: null}
    commentary:
      top_3_drivers: "1) Cost of revenue ran at 67.9% of revenue against 60.0% budgeted (−$334K GP). 2) Volume: 2,150 units against 2,250 budgeted (−$200K GP). 3) Lower cost of revenue from the lower volume (+$174K GP)."
      what_changed: "Revenue $290K (6.4%) under budget; cost of revenue $160K (5.9%) over; gross margin 32.1% against 40.0%."
      needs_attention: "The cost rate: $334K of the $450K gross-profit shortfall."
    commentary_state: draft

  - unit_id: SITE-LDS
    unit_id_verbatim: "Leeds"
    currency: USD
    recipient: {name: "Regional manager", role: RM}
    flagged_lines: []
    checked_nothing_wrong: true
    bridge_status: computed
    drivers: []
    gross_margin_pct: {actual: 0.412, budget: 0.405, prior_year: 0.398}
    commentary:
      top_3_drivers: "Checked, nothing wrong: no line exceeded both the 5% threshold and the $50,000 floor."
      what_changed: "No material change."
      needs_attention: "None this period."
    commentary_state: draft
```

Both Denver lines pass both thresholds, so both are decomposed. The drivers
add to the gross-profit change: −334,000 − 200,000 + 174,000 − 90,000 + 0 =
−450,000, which is gross profit of $1,350,000 against $1,800,000 budgeted. `prior_year` is null for Denver's gross margin because the
prior-year line was not loaded for that site; it is not measured, not zero.

---

## Missing behavior for the consumer

| Situation | What `board-pack-builder` does |
|---|---|
| No commentary received | Degrades. Build the pack; the narrative says variance commentary was not available for this period, and the gap goes on the CFO's open questions |
| `period` differs from the pack's period | Required. Blocks; commentary for another period is not this one |
| `run_close_day` is not 10 | Degrades. Say which close day the commentary was run on |
| A unit with `checked_nothing_wrong: true` | Degrades. Say the unit was checked and nothing passed both thresholds. Never drop the unit |
| A unit with `untested_lines` | Degrades. Name each untested line and its reason as not measured; the unit is not shown as clean |
| `bridge_status` is `not computed` | Degrades. Say volume, price and mix were not computed for that unit and why (units and price not supplied, or unit measures conflict). Never present the remaining drivers as the full set |
| `units[].currency` differs from the pack's currency | Degrades. Quote that unit's figures in its own currency, unpriced, not converted; never sum them with other units |
| `commentary_state` is `draft` | Degrades. Use it in the draft narrative; the pack is itself a draft for the CFO |
| `recipient` null | Optional for the board pack |
| `gross_margin_pct` field null | Degrades. Not measured for that comparator; never shown as 0% |
| `materiality.confirmed` is `false` | Degrades. Repeat that the thresholds are unconfirmed and every flag is `policy_pending` |
| `materiality.tests` present (v1.4) | Degrades. Name the test beside each flagged line from its `flagged_by` ("flagged by the quarterly site test"). A quarterly pack uses commentary with `period_type: quarterly`; a monthly run's flags are never presented as the quarter's. A test with `applied: false` is named with its `not_applied_reason` on the CFO's open questions |
| `units[].totals` present and the pack's own ERP read has no budget | Optional. Cite the unit budget totals from this payload, naming it as the source, before reporting budget as not measured |
| `units[].totals` absent | Optional |
