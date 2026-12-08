# The 13-week cash forecast and the cash tracker

Load this before Step 8.

```
13-week cash: opening cash + collections (from AR aging and collection
  pattern) − disbursements (AP, payroll, debt service, capex) = closing cash,
  per week
Minimum liquidity = closing cash + revolver availability
```

---

## The inputs, each a row in the sources block

| Input | Source | If missing |
|---|---|---|
| Opening cash, week 1 | ERP cash balance, with its "as of" date | Forecast not built |
| AR aging | ERP (NetSuite or Business Central) or its export | Collections not computed |
| Collection pattern | No configured source: asked for, cited "supplied in chat, <date>" | Collections not computed |
| Approved billings and renewals forecast (`bill_date, amount, currency, type, approved`) with its coverage date | Asked for | Runoff analysis only |
| Billing lag pattern (`weeks_after_billing, share`) | Asked for | Runoff analysis only |
| AP due | ERP | AP disbursements not measured |
| Payroll | Workday or ADP export, folder from `portco.export_folders` | Payroll disbursements not measured |
| Debt service | ERP | Not measured |
| Capex disbursements | ERP | Not measured |
| Revolver availability | No configured source: asked for | Minimum liquidity not computed |

Never fill a missing input with a typical figure, and never name one even to
reject it, per
[../../../shared/secret-config.md](../../../shared/secret-config.md).

## The weekly roll

1. The plugin has no default for which day a week starts. With
   no tracker, ask and record the answer as the weekday of `week_start`;
   later runs read it from the tracker. Unattended with no tracker: the
   weekday of the ERP cash balance date, labelled as the method used. Week 1 opens
   at the ERP cash balance as of the latest such weekday, so a re-run in the
   same week keys the same `run_week`. The forecast states each week's dates.
2. Collections per week are the AR aging applied through the collection
   pattern the user supplied, as they defined it. The pattern's definition is
   quoted in the figures block.
   Approved forecast billings and renewals are collected through the lag
   pattern from their billing week, in their own row
   (`forecast_collections`), never merged into open-AR collections. Rows not
   marked approved are listed under `billings_not_approved` and not used.
3. Disbursements per week are AP + payroll + debt service + capex, each its own
   row.
   A flow in another currency (GBP AR, SC-UK AP and payroll) is translated
   at the latest supplied period-end rate, the same rate used for opening cash
   (for FY26-P09, 1.2700), stated once in the figures block as the method used.
   No separate forecast-week rate is asked for. Only when no period-end rate
   was supplied at all are those lines unpriced and closing cash not measured.
4. Closing cash = opening + collections − disbursements. The next week opens at
   that closing cash, unrounded: amounts are Decimal cents and are rounded only
   for display, per [../../../shared/computed-figures.md](../../../shared/computed-figures.md)
   ("Precision").
5. Two check rows per week: **computed roll**, opening + collections −
   disbursements − closing = 0; and **continuity**, opening of week n −
   computed closing of week n−1 = 0. A comparison of a source workbook's own
   balances with the computed ones is a third, separate row, never one of
   these two.
6. From the first week any category is not measured (no source, a source that
   stops covering, a flow with no rate), closing cash and minimum liquidity
   for that week, and opening, closing and minimum liquidity for every later
   week, are not measured. The rows that did arrive are still shown, labelled
   "excludes <category>: not a closing cash." A source workbook's own opening
   balances and flow subtotals go in `source_opening` and
   `known_flows_subtotal`, never in `opening_cash`. Week-1 opening cash not
   supplied: no week is measured. Revolver availability not supplied:
   minimum liquidity is not measured in any week, and the lowest week is not
   named.

## Operating forecast or runoff analysis

The run is an **operating forecast** only when approved billings and
renewals, and every disbursement source (`--covered-through`), cover the
last forecast week. Otherwise it is a **runoff analysis**: existing AR
collected and existing commitments paid, nothing new billed. Its title,
header and saved scope say "Runoff analysis, not an operating forecast", and
each gap in `operating_forecast_gaps` is listed. A runoff is never presented
as the forecast.

## Overdue disbursements

An AP, payroll, debt or capex item due before week 1 and not paid is
overdue: it is placed in week 1 and listed under `overdue_disbursements`,
never dropped.

## Minimum liquidity

Computed per week as closing cash + revolver availability. Because "minimum
liquidity" can mean each week's figure or the lowest week's, the forecast shows each week and marks the lowest one, and says which week it
is.

## Partial windows

The AR aging, the AP data and the payroll export each have their own "as of."
Where they differ, state the dates and name exactly two choices: scope the
forecast to the overlap, or refresh the lagging source and re-run, per
[../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md).

---

## The cash tracker

Path: `${CLAUDE_PLUGIN_DATA}/trackers/covenant-lender-reporting.csv`, per
[../../../shared/state-location.md](../../../shared/state-location.md). Read at
the start of each run, updated at the end, weekly.

One row per forecast week per run:

| Column | Holds |
|---|---|
| `run_week` | The week the run was for (its start date) |
| `generated_at` | Timestamp with zone, read from the clock by `scripts/cash13.py`, never typed |
| `week_n` | 1–13 |
| `week_start`, `week_end` | Dates |
| `opening_cash`, `collections`, `disbursements`, `closing_cash` | Amounts, or `not measured` |
| `revolver_availability`, `minimum_liquidity` | Amounts, or `not measured` |
| `source_opening`, `known_flows_subtotal` | A source workbook's own figures, blank when none; never copied into `opening_cash` |
| `currency` | ISO code |
| `sources_as_of` | Each source and its "as of" |

A re-run for the same `run_week` replaces that run's thirteen rows. It never
appends a second set. The tracker holds only the columns above (it does not
track actuals against the prior forecast).
