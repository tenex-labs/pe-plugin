# EBITDA, the bridge and the KPIs

Load this before Step 4. Every formula below is the plugin's rule, stated exactly,
and every one is computed in code into the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## The formulas

```
Reported EBITDA = net income + interest + taxes + depreciation + amortization
Adjusted EBITDA (board) = reported EBITDA + add-backs tagged board
EBITDA bridge: prior period (or budget) adjusted EBITDA + revenue change
  − COGS change − opex change ± add-back change = current adjusted EBITDA
Cash conversion = (EBITDA − capex) ÷ EBITDA
Gross margin % = gross profit ÷ revenue
```

Standard KPIs: revenue growth % (YoY, vs. budget), gross margin %, EBITDA
margin %, cash conversion. SaaS portcos add ARR, NRR and GRR from the sector
defaults, [../../../shared/sector-defaults.md](../../../shared/sector-defaults.md):
a draft starter set. A fund-layer or portco-layer config
value overrides it.

---

## Reported EBITDA — the five parts

Each part is a row in the figures block, with the P&L lines it was summed
from. The plugin has no fixed list of chart-of-accounts lines for interest,
taxes, depreciation and amortization, so the lines used are shown, never
assumed silently.

**Which net income.** For a multi-entity portco the consolidated close carries
both `pl_totals.net_income` (before NCI) and `net_income_attributable` (after
NCI). The plugin has no default for which feeds reported EBITDA.
Use the one the sponsor template's definition names; where it names none, ask.
Unconfirmed, reported, board adjusted and LTM EBITDA are withheld with the
reason "net income basis not named by the template definition or confirmed";
they are never filled on an assumed basis. Record the choice as
`net_income_basis` on the payload and in the figures block, every run.

A part with no line found is **not measured**. That is different from a part
whose line exists and holds zero. Attended, ask; unattended, reported EBITDA
is not computed and the row says which part was missing.

---

## The add-back list, item by item

The list is `portco.add_backs` in the config, one list shared with
`covenant-lender-reporting`. In the reply it is
"your saved setup (add-backs)"; an item with no amount is named in plain
words ("Executive recruiting fees: no FY26-P09 amount in your saved setup"),
never by its path in the config.

| The item | In board adjusted EBITDA? | Where it goes on the payload |
|---|---|---|
| `tag: board` | Yes, full amount | `add_backs_applied` |
| `tag: both` | Yes, full amount; no cap in the board view | `add_backs_applied` |
| `tag: bank` | No | `add_backs_not_applied`, reason "tagged bank only" |
| `tag: null` | No; applied by no consumer | `add_backs_not_applied`, reason "untagged" |
| Amount null for the period, attended | Asked for; applied once supplied, `amount_source: "supplied in chat, <date>"`, and written back to the config | `add_backs_applied` |
| Amount null for the period, unattended | No | `add_backs_not_applied`, reason "amount not supplied for <period_id>" |
| Amount in another currency | No: unpriced, not converted | `add_backs_not_applied`, reason "amount in <currency>, pack in <currency>: unpriced, not converted" |

Approval is by tag only: the config carries no per-add-back approval field,
so none is invented. A period with no `amounts` entry for an add-back is "no amount in
your saved setup for <period_id>": not applied for the current period and named;
for a bridge comparator it is counted as no add-back that period, and the
bridge notes say so as the method used.

The `cap` field is never applied here. The worked example in
[../../../shared/contracts/board-pack-figures.md](../../../shared/contracts/board-pack-figures.md)
shows a `both` severance of $140,000 applied in full; it is capped at 10% of
EBITDA only in the bank view.

**A `bank`-only add-back never enters board adjusted EBITDA.** It is listed
under `add_backs_not_applied`, so `covenant-lender-reporting` can add it to
bank EBITDA when the credit agreement makes it eligible. It never appears
inside the board pack.

---

## The bridge, and how to tell it closes

1. Fix the comparator: prior period or budget, as the sponsor template says,
   or as the user chooses. Never both silently; if the template shows both,
   build two bridges.
2. Build the comparator's adjusted EBITDA the same way as the current one:
   reported EBITDA from that period's P&L (or budget), plus that period's
   add-back amounts tagged board from the config. A comparator add-back with no
   amount for that period is asked for, or the bridge is not measured.
3. Compute each step: revenue change, COGS change, opex change, add-back
   change (current applied total − comparator applied total).
4. **The check row.** Comparator adjusted EBITDA + the steps − current adjusted
   EBITDA = 0. The check is a row in the figures block.
5. If the check is not zero, the P&L holds a line that is none of revenue, COGS
   or opex (other income or expense, for instance), or the five EBITDA parts
   overlap the opex lines. The residual is shown as its own line, labelled
   "not in revenue, COGS or opex," and put on the questions for the CFO. It is
   never folded into opex to make the bridge close.

---

## The KPIs

| KPI | Formula | Basis to name |
|---|---|---|
| Revenue growth %, YoY | The sponsor template's definition where it gives one; otherwise (current revenue − prior-year revenue) ÷ prior-year revenue, named as such | Prior-year revenue source and date |
| Revenue growth %, vs. budget | As above, against budget revenue | Budget source |
| Gross margin % | gross profit ÷ revenue | Which lines make gross profit |
| EBITDA margin % | EBITDA ÷ revenue | Reported or board adjusted EBITDA: the template's choice; where it names none, show both, each labelled |
| Cash conversion | (EBITDA − capex) ÷ EBITDA | Which EBITDA, as above; capex source and date |
| ARR (SaaS) | Per `company_definitions.arr_definition` | Quoted from the customer section's `arr_total` (contract v1.2), with its `as_of`; absent: not measured, never 0 |
| NRR (SaaS) | (starting ARR + expansion − contraction − churn) ÷ starting ARR | Quoted from the customer section, with its `retention_window` |
| GRR (SaaS) | (starting ARR − contraction − churn) ÷ starting ARR | Quoted from the customer section, with its `retention_window` |

NRR and GRR are quoted from the payload, never recomputed: a second
computation that differs in the last digit is two numbers for one figure.

A ratio whose denominator is zero or not measured is not computed, and the
row says why.

---

## Worked example — August, multi-entity

From the payloads in the shared contracts:

| Figure | Value | Computed from |
|---|---|---|
| Reported EBITDA | 3,702,480 | 2,002,480 + 420,000 + 610,000 + 380,000 + 290,000 |
| Add-backs applied | 785,000 | 260,000 + 75,000 + 140,000 + 310,000 (synergies supplied in chat, 2026-09-11) |
| Board adjusted EBITDA | 4,487,480 | 3,702,480 + 785,000 |
| `net_income_basis` | consolidated net income before NCI | `pl_totals.net_income` |
| LTM board adjusted EBITDA | not measured | FY25-P09 to FY26-P07 not available in this session |
