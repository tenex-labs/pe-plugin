# The variance script — how to run it and what it prints

Load this at Step 4.

`scripts/variance.py` computes every figure this skill reports: variance $
and % against budget and prior year, the flag rule, the revenue bridge, the
cost rate and volume effects, the ranking, the gross-profit sums and gross
margin %. It uses the Python standard library only, Decimal arithmetic,
money rounded to 2 dp half-up and percentages to 6 dp. Apart from
`executed_at` (the clock), the same inputs give byte-identical output every
run. Figures are quoted from its JSON, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md);
nothing is recomputed by hand.

```
python3 "${CLAUDE_PLUGIN_ROOT}/skills/variance-drivers/scripts/variance.py" [options]
python3 "${CLAUDE_PLUGIN_ROOT}/skills/variance-drivers/scripts/variance.py" --selftest
```

The script sits in `scripts/` beside SKILL.md, so a session without
`${CLAUDE_PLUGIN_ROOT}` runs it from the skill folder's own path.

---

## Options

| Option | What to pass | When absent |
|---|---|---|
| `--gl` | The actuals / budget / prior-year export at GL level (columns `site, account, account_name, line_type, currency, actual, budget, prior_year`; `site_name`, `entity_id` when present) | Required |
| `--period`, `--run-close-day` | The period and the close day the run uses | Required |
| `--grain` | `site` or `entity`: the user's answer; unattended with none named, `entity` (Step 2) | Required |
| `--config` | `${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml`, for `materiality` | Thresholds from the overrides below, or none |
| `--period-type` | `monthly` or `quarterly`: which materiality tests apply | `monthly`, or `quarterly` when the period id carries Q1–Q4 |
| `--variance-pct`, `--dollar-floor`, `--floor-currency` | Only a value the user gave for this run | Config `materiality`; with neither, nothing is flagged and the output says the thresholds are missing |
| `--units` | The units and price file (`site, unit, actual_units, actual_price, budget_units, budget_price, currency, source`; optional `account`, `actual_unit`, `budget_unit`) | Bridge not computed: units and price not supplied |
| `--units-line UNIT=ACCOUNT` | The one revenue line each unit's units and price measure, as the file or the user names it | Bridge not computed for that unit, with the reason |
| `--fx-rates-file` | A supplied rates file (`currency_pair, period_id, rate_type, rate, source`); the period's `period_average` row to the floor currency is used | That unit's $ test is not run: unpriced, not converted |
| `--fx-average CCY=RATE`, `--fx-source` | A rate supplied in chat, with "supplied in chat, <date>" | Same |
| `--recipients` | The GM/RM file (`site, gm_or_rm, source`) | `recipient` is null |
| `--run-date` | The date the run is for, only when the user states one | Today, from the system clock |
| `--out` | A path to keep a copy of the JSON | stdout only |

Never pass a value nobody supplied. A missing input is reported by the script
as missing; that is the correct output.

## What it computes, and the methods it uses

- Variance % against prior year divides by |prior year|, shown beside the figure as the method used.
- A zero or blank comparator leaves variance % `not measured`; the line goes in
  `untested_lines` with the reason, and the unit is never "Checked, nothing
  wrong".
- Only lines flagged against budget are decomposed, and only revenue and cogs
  lines. A flagged revenue line other than the one the units are tied to is
  listed in `revenue_lines_not_computed`. A flagged opex line is listed in
  `flagged_opex_unranked`.
- The cost rate effect uses the unit's total revenue lines as revenue, and is
  computed unrounded as `actual cost − budget cost × actual revenue ÷ budget
  revenue`, which equals the cost rate formula; volume is the remainder.
- Prices are used exactly as supplied. Mix is the revenue variance less the
  rounded volume and price effects, so the bridge adds to the cent.
- Drivers rank by |GP impact|, ties broken by driver type then line.
- Flags on unconfirmed thresholds: with no `meta.field_confirmations` entry
  for `portco.materiality` (or for both `variance_pct` and `dollar_floor`),
  every flagged line still computes and carries `status: policy_pending`;
  `materiality.confirmed` is `false`. A threshold passed with
  `--variance-pct` or `--dollar-floor` does not confirm it: confirmation is
  recorded in the config after a yes.
- Future-dated inputs: a units, rate or recipient row whose source date
  ("supplied in chat, <date>") is after the run date is listed in
  `future_dated`. A units row or rate is not used (the bridge or $ test says
  why); a recipient is flagged. The GL export carries no as-of column, so its
  file name date, else its modified time, is compared and a future one is
  flagged.

## What it prints

One JSON object. Per unit, under `units[]`:

| Field | Use |
|---|---|
| `flagged_lines`, `one_test_only`, `not_flagged_lines`, `untested_lines` | Every line against each comparator, in its bucket, with `variance_dollar`, `variance_pct` and, for a unit not in the floor currency, `variance_floor_currency`. Each flagged line has `status` `flagged` or `policy_pending`. With materiality tests from a v1.4 config, a flagged line also has `flagged_by` (the test names) and a one-test-only line has `test`; `materiality.tests` lists every test that matched, with `applied`, `not_applied_reason`, `complete`, `missing` and `flag_status` |
| `revenue_bridge`, `cost_bridge` | The inputs and effects, with the units' source |
| `drivers` | Ranked, each with `gp_impact` and its `formula`, verbatim |
| `bridge_status`, `bridge_detail` | The contract enum, and which line was not computed and why |
| `gp_bridge` | Drivers sum, GP variance of decomposed lines and their difference, and GP variance from lines not decomposed |
| `gross_margin_pct`, `gross_profit` | Actual, budget, prior year; `not measured` where an input is missing |
| `checked_nothing_wrong`, `checked_nothing_wrong_line` | True only with no flagged line and no untested line |
| `recipient` | GM or RM as supplied |

Top level: `executed_at`, `run_date` and `run_date_basis` (the clock time of
this run and the date it ran for); `future_dated`; `provisional_awaiting_person`
(one line each for the "Provisional, awaiting a person" list); `materiality`
with `confirmed`, `confirmation` and `flag_status`.

`figures` holds the figures block rows (`figure`, `value`, `display`,
`computed_from`, `source`, `filter`). Money values are exact strings;
`display` carries the same value formatted with its currency. Absent values
are the literal strings `not measured`, `not computed` or `unpriced, not
converted`, never `0`. The script writes no commentary: Step 7 drafts it from
these rows.

## When it fails

A bad or missing input exits with code 2 and one line on stderr
(`variance.py: ERROR: ...`), and prints nothing on stdout. Report that line,
say no figures were computed, and stop. Do not fall back to computing by hand.
