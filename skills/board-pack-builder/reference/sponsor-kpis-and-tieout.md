# Sponsor-reporting mode: KPIs, the period-over-period check and the tie-out

Load this before Step 12 (sponsor-reporting mode). The calculations, verbatim:

```
KPIs per the fund's definitions; common ones: revenue, gross margin %,
  adjusted EBITDA, cash, net debt, ARR, NRR, headcount
  (FTE = full-time + part-time hours ÷ standard hours), revenue per FTE.
Period-over-period check: flag if |change %| exceeds the threshold or the
  value breaks sign.
Tie-out: template revenue and EBITDA = board pack for the same period.
```

Every result is computed in code into the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## The KPIs

The template decides which KPIs appear; the fund's definitions decide how each
is computed. The list below is the common ones, with the source for each.
Where the fund's definition and this table differ, the definition
wins and is quoted in the figures block.

| KPI | Source | Notes |
|---|---|---|
| Revenue | ERP, or consolidated close `pl_totals.revenue` | Provisional when the close is |
| Gross margin % | ERP or consolidated close | Per the fund's definition of gross profit |
| Adjusted EBITDA | ERP or consolidated close, plus the config add-back list | Per the fund's definition. Never copied from `board-pack-figures` |
| Cash | ERP balance sheet | As of period end |
| Net debt | ERP balance sheet | Per the fund's definition |
| ARR | CRM | Per the fund's definition; the portco's own `arr_definition` is named beside it when they differ |
| NRR | Per the fund's definition | Not measured when the definition needs data none of the sources return |
| Headcount, FTE | HRIS export (Workday or ADP) | See below |
| Revenue per FTE | Revenue ÷ FTE | Not computed when FTE is not |
| Bookings, pipeline | CRM | Per the fund's definitions. Where the definition does not say whether one-time fees, services or multi-year terms are in or out: asked attended; unattended, not measured and a CFO question |

## The EBITDA KPI's net income basis

Adjusted EBITDA is computed from the financials and the config add-back list,
per the fund's definition. **Each KPI's net income basis comes from that
KPI's own fund definition.** The EBITDA KPI (K03) never borrows another KPI's
basis: K10 "attributable" is K10's basis only. A definition that says "per
the board pack" takes the board-pack payload's
`reported_ebitda.net_income_basis` (before NCI → `before_nci`); `kpis.py`
reads it from `--board-pack` and names it as "fund K03 definition: per the
board pack". `--net-income-basis` is used only when the definition names no
basis and there is no board pack; then ask for it attended, and leave EBITDA
not measured unattended. **Never copy it from the board-pack payload**; that
payload is the tie-out's comparator, and copying it makes the check
circular.

## Single entity: the ERP P&L

With no consolidated close, `kpis.py` reads the period's row of the ERP's
monthly P&L, passed with `--pl-csv`: `period_id, revenue, cogs, opex,
other_income, depreciation, amortization, interest, taxes,
net_income_before_nci`, and optionally `net_income_attributable` and
`currency`. Earlier rows feed LTM revenue, as they do for a multi-entity
portco.

- Each KPI reads only the columns it needs. A blank column withholds the KPIs
  that need it and names the column; it is never read as zero.
- Net income is the ERP's own. A fund definition that says "attributable"
  reads `net_income_attributable`, withheld when that column is blank.
- A row in a currency other than the reporting currency is unpriced, not
  converted.
- No row for the period: every financial KPI is not measured, with the
  period named.

## FTE

```
FTE = full-time + part-time hours ÷ standard hours
```

Read as the full-time count plus (part-time hours ÷ standard hours), the
reading the formula's order gives. Standard hours have no system source and
are not held in the config: ask, and cite "supplied in chat,
<date>." Without them, part-time hours are unpriced, not converted: FTE is not
computed, the full-time count is shown alone and labelled as only that, and
revenue per FTE is not computed.

A part-time employee whose scheduled hours are blank is **not measured**,
named by employee id: the hours are never filled with 0 or a default. Partial
data is reported as partial, per
[../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md):
FTE is computed over every other employee and labelled partial, for that
employee's entity and for the group, with the employee named as the exclusion
(for example "FTE 234.0, partial: EMP-00174 (PL-US, part-time) has no
scheduled hours and is not measured"). Revenue per FTE on a partial FTE is
labelled partial the same way. The partial label travels with the figure into
every draft that carries it, an ad hoc reply included. This is a missing
input, not a currency case: never label it "unpriced, not converted".

## The period-over-period check

1. Last period's values have no system source. Ask the user to supply them or the prior upload file. Not supplied: every
   value's check is **not checked**, never "no breaks."
2. Change % for each KPI: (this period − last period) ÷ |last period|, named
   in the figures block as the formula used.
3. Flag when |change %| exceeds the threshold (supplied in chat).
4. Flag when the value breaks sign (positive to negative or the reverse),
   regardless of size.
5. Last period zero: change % is not computed; the sign check runs.
6. A value not measured this period: neither check runs.
7. Values that pass both: the "Checked, nothing wrong" block.

## The tie-out

Comparator: the `board-pack-figures` payload,
[../../../shared/contracts/board-pack-figures.md](../../../shared/contracts/board-pack-figures.md).

| Situation | What happens |
|---|---|
| No payload | Template filled; tie-out not checked, and the output says so |
| `period.period_id` differs | Tie-out blocked |
| `cfo_review_state: pending` | Tie out; say the board pack is unreviewed |
| `provisional_reasons` not empty | Repeat them beside the tie-out |
| `net_income_basis` differs from the fund's definition | Flagged as a tie-out difference, basis named |
| `upstream_checks` or `source_closes` absent | Tie-out withheld: the payload does not show the close tied |
| A board-pack figure withheld | That comparison withheld with the same reason |

Revenue compares to `revenue`. EBITDA compares to the board figure the fund's
definition names, `reported_ebitda.value` or `board_adjusted_ebitda`. Where it
names neither, both comparisons are shown and the basis is flagged unresolved.
Any non-zero difference is flagged with both figures and the amount; no
tolerance is applied. Each comparison prints both values,
both bases and the sha256 of the source closes on each side; when the digests
differ the two skills read different files, and that is said. A quarter on
either side is the sum of the three monthly closes as translated in each
close. The flag does not hold the KPI: a tie-out difference is flagged, not
held.

The tie-out result is this skill's own output. It is never written back into
the board-pack payload.
