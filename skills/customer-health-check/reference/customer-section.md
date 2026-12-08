# NRR, GRR, the customer section and the health tracker

Load for Steps 9–11 of `customer-health-check`.

The calculation: board-pack customer section: NRR = (starting
ARR + expansion − contraction − churn) ÷ starting ARR; GRR = (starting ARR −
contraction − churn) ÷ starting ARR; top 10 accounts by ARR with status.

---

## NRR and GRR

| Part | From |
|---|---|
| Starting ARR | CRM ARR at the start of the retention window, per the config's ARR definition |
| Expansion, contraction, churn | CRM ARR changes over the window, per account |
| Window | Supplied at run time, or the definition recorded in the tracker |

Computed in code, printed with every part so the arithmetic is visible:
NRR = (18,400,000 + 2,100,000 − 450,000 − 900,000) ÷ 18,400,000 = 1.041.

- A component the CRM cannot give for the window (no ARR history): NRR or GRR is
  not measured, never computed with that part as zero.
- NRR and GRR are computed per currency: one cohort, starting ARR and set of
  components for each currency, each ratio reported separately with its
  window. Never blended and never converted. The payload's `nrr`/`grr` carry
  the section `currency`; every currency's ratio and components, that one
  included, go in `by_currency`.
- The starting cohort is accounts with positive ARR at the window start; an
  account with negative CRM ARR is left out of the cohort and named as a data
  defect.
- An expansion or churn mentioned only in a note is per note text, not a data
  join.

## Top 10 accounts by ARR

Ranked by CRM ARR. Each row: `rank`, `account_id`, `account_id_verbatim`,
`account_name`, `arr`, `segment`, `status`, `status_basis`, `health_score`.

| Account | `status` | `status_basis` |
|---|---|---|
| New customer (milestones record, `first_value` not done) | `on_track`, `late`, `stalled` or `not measured` | `milestones` |
| Live customer | `red`, `amber`, `green` or `not measured` | `health_score` |

The basis is stated per row.
A `not measured` row is never shown as green. `health_score` is null when not
measured.

## The payload

A YAML document, saved and never printed in the reply (the full YAML is an
admin export, on request only), first line `contract: customer-section`, second
`contract_version: "1.3"`, in the exact shape of
[../../../shared/contracts/customer-section.md](../../../shared/contracts/customer-section.md):
`portco`, `as_of`, `retention_window`, `arr_definition`, `currency`, `sources`
(sentiment cited as supplied in chat where it was), `nrr`, `grr`,
`at_risk_arr`, `not_measured_renewing_180`, `by_currency`, `top_accounts`.

`by_currency` has one entry per currency in the CRM pull, the section
`currency` included, each with `currency`, `arr_total`, `nrr`, `grr` and
`at_risk_arr` (`value` and `accounts`, present even when empty), computed over
that currency's accounts alone and stated in that currency. The section
currency's entry equals the single-currency fields. A figure not computed for
a currency is withheld with its reason, never 0.

It is internal: it goes to `board-pack-builder`, never to a customer. The
skill saves it to `${CLAUDE_PLUGIN_DATA}/handoffs/customer-section-<as_of>.yaml`
(per
[../../../shared/state-location.md](../../../shared/state-location.md)); a re-run
for the same `as_of` replaces it. The consumer reads the latest, names the file
and its modified date, and asks the user to point to the file or paste its
admin export only when none is saved. In the reply, in place of the payload:
"Saved the customer section for the board pack: Saved to the plugin data
folder (handoffs/customer-section-<as_of>.yaml, trackers/customer-health-check.csv), <date> <time>."

## The health tracker

`${CLAUDE_PLUGIN_DATA}/trackers/customer-health-check.csv`, with a
`record_type` column:

- `account_week` rows: `week_start`, `account_id`, `account_id_verbatim`,
  `segment`, `arr`, `currency`, `renewal_date`, `usage_ratio`,
  `usage_basis`, `contact_gap_days`, `open_tickets`, `sentiment`,
  `health_score`, `band`, `milestone_kickoff`, `milestone_go_live`,
  `milestone_first_value`, `flagged`, `run_at`.
- `definition` rows: `name` (`sentiment_source`, `scaling`,
  `retention_window`), `value`, `supplied_at`.

A figure not measured is written `not measured`; a milestone not checked is
written `not checked`. Never `0`.

**Idempotent.** A re-run for the same week replaces that week's `account_week`
rows. Definition rows are replaced only when a new value is supplied.

After writing: *Saved to the plugin data folder (<file>), <date> <time>.*
