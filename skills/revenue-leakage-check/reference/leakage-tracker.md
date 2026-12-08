# The leakage tracker

Load at Steps 1 and 11. The skill logs each finding in the leakage tracker
and follows it to resolution (credit, rebill, or accepted); every finding
carries a resolution of credit, rebill, accepted, or open.

**Path:** `${CLAUDE_PLUGIN_DATA}/trackers/revenue-leakage-check.csv`, a
spreadsheet, per [../../../shared/state-location.md](../../../shared/state-location.md).
Read at the start of each run, updated at the end.

---

## Columns

One row per finding: one per contract and period, with its causes listed.

| Column | Holds | Never |
|---|---|---|
| `finding_id` | Stable across runs: `<period>-<contract>-billing` (an older per-kind id for the same contract and period is reused) | Re-numbered on a re-run, or changed when under-billing turns to over-billing |
| `period_id` | The fiscal period the finding was first found in, from the config's fiscal calendar | Inferred from the run date |
| `customer_id` / `customer_id_verbatim` | The normalized key and the ERP or CRM's own value | Only one of the two |
| `contract_ref` | The contract document and where it was read (Docusign or the export folder) | |
| `kind` | `under-billing`, `over-billing`, `no invoice matched`, `ARR gap`, `roll-forward difference` | A separate `missed escalator` or `unbilled usage` row: each is a cause in `causes` |
| `causes` | The causes of the contract's leakage with their amounts (`missed escalator 100.00; unbilled usage 50.00`) | Summed again |
| `superseded_by` | On a separate component row written by an earlier version: the contract's one finding it was folded into. Kept, never summed | Deleted |
| `amount` / `currency` | The figure from the figures block, in its own currency, sign kept: over-billing is negative (`-2100.00`) | Converted on an assumed rate; over-billing written as a positive figure |
| `resolution` | `credit`, `rebill`, `accepted` or `open` | Blank |
| `resolution_date` | Set when a person confirms the resolution | Zero, or filled while `open` |
| `resolved_by` | The person who confirmed it in the conversation | Inferred |
| `evidence` | The credit memo or rebill invoice the resolution rests on, when there is one | |
| `terms_basis` | `read from the signed contract`, `per extract, accepted by <name>, <date>`, or `per extract, not read from the signed contract` | Blank |
| `inputs_digest` | A digest of the contract row, its period invoice lines and its usage row, from the script | Recomputed by hand |
| `prior_resolution` | A resolution voided because the finding's inputs changed, with who, when and the run that voided it | Deleted |
| `last_run` | The run date and period that last touched the row | |

---

## The lifecycle

1. **A new finding opens as `open`**, with a null resolution date.
2. **Each later run re-checks every `open` finding** against that period's
   invoices. A credit memo or a rebill invoice that may resolve it is shown
   with the finding and labelled *proposed, awaiting approval*.
3. **A person confirms**, for that finding: credit, rebill or accepted. The
   row is updated only then. A yes covers exactly the findings shown.
4. **An unattended run** proposes and records nothing. Every proposal stays
   listed for the person who reads the report.
5. **A resolved finding stays in the tracker.** It is not deleted, so next
   month's run can tell a recurring leak from a new one.

## Idempotence

A re-run for the same period updates that period's rows in place; it never
appends a second set. A finding's `finding_id` is the same on every run, so a
re-run after a late export lands updates the row in place.

- **Measured fields** (`kind`, `amount`, `causes`, `currency`, `terms_basis`, `inputs_digest`,
  `last_run`) are refreshed on every run.
- **Resolution fields** (`resolution`, `resolution_date`, `resolved_by`,
  `evidence`) are never reset by a re-run whose inputs for that finding are
  unchanged.
- **When a finding's inputs changed** (its `inputs_digest` differs), a
  recorded resolution is moved to `prior_resolution` with the date it was
  voided, and the finding re-opens as `open`. The report names each one.

`scripts/leakage.py --tracker` returns the merged rows, their `sums` per
currency and resolution (equal to the period's total leakage on a first run)
and one event per finding in `tracker_merge`; the tracker is written from
that. A finding not seen on a re-run is kept, its amount set to 0.00, and
named.

## The first run

With no tracker on disk, say so and start a new one. "No prior findings" on a
first run means none were recorded, never that there were none.
