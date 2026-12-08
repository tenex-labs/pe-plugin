# Reconciliations — the seven, and how each one fails quietly

Load this at Step 5, before computing any difference.

The formulas:

```
Reconciling difference = GL balance − subledger or bank balance; item open if above materiality.
Deferred revenue roll-forward: opening + billings − revenue recognized = closing; difference to GL flagged.
Revenue recon: revenue recognized in GL vs. revenue schedule by contract.
```

Every result is computed in code and printed from the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## One row per reconciliation, always

Each entity gets seven rows, in this order: cash, AR, AP, deferred revenue,
revenue, accruals, prepaid. A reconciliation that could not run is still a row,
with status `not checked` and the reason. Leaving it out reads as reconciled.

| Reconciliation | GL side | Comparison side | Where the comparison comes from |
|---|---|---|---|
| Cash | GL cash balance | Bank balance | Bank feed, through the ERP connector or export |
| AR | GL AR control | AR subledger | ERP connector or export |
| AP | GL AP control | AP subledger | ERP connector or export |
| Deferred revenue | GL deferred revenue | Roll-forward closing balance | Computed, below |
| Revenue | Revenue recognized in the GL | Revenue schedule by contract | Asked at run time |
| Accruals | GL accruals | Subledger or supporting schedule | Asked at run time where the ERP holds none |
| Prepaid | GL prepaid | Subledger or supporting schedule | As for accruals |

A value the user supplies is cited in the figures block as "supplied in chat,
<date>." A value not supplied leaves its row not checked. A typical figure is
never substituted, and never named.

---

## The three statuses

| Status | When |
|---|---|
| `reconciled` | Both sides read, and the difference is zero, or within a **confirmed** reconciliation tolerance in the same currency |
| `open` | Both sides read, and the difference is above materiality under the test recorded for this period |
| `not checked` | A side could not be read; the currencies differ with no rate; no materiality test applies and the difference is not zero; or the difference is not zero, not above materiality, and no confirmed tolerance covers it |

A zero difference is reconciled under any test. A non-zero difference with no
recorded test is never guessed into either of the other two.

## Balance check and task status, kept apart

A reconciliation row has a **balance check** (ties, within tolerance, above
materiality, or not checked) and, separately, the **status of the
close-calendar task** that covers it. A passing balance check never completes
the task. Where a difference is within tolerance but its task is still open,
the row reads, for example:

> Balance within tolerance; 1,250.00 USD bank fee posting pending (Senior accountant).

That one label (`follow_up`) is used in every view: the reconciliation
table and grid, the saved tracker row, the figures block, "since the last
run", the report's `follow_up` column and the status note's own block,
**"Balance checked; task still open"**. The item is never listed as
unreconciled, and never under "Checked, nothing wrong". Its status stays
`reconciled` in the close status the consolidator reads.

The task keeps its owner action until a person records it complete, with
evidence. The script gives the balance check per row (`balance_check`), the
related tasks matched by name (`related_tasks`) and these lines
(`balance_follow_ups`). A task named for another entity is never this
entity's follow-up.

## Long tables: the grid in the reply, the detail in a report file

Right under the grid, the reply names the saved detail with its saved line:
`Saved the full reconciliation detail: Saved to the plugin data folder (reports/close-manager-reconciliations-<period_id>.csv), <date> <time>.`

With more than 15 reconciliation rows (three entities give 21), the reply
follows "Long tables and numbers" in
[../../../shared/artifact-style.md](../../../shared/artifact-style.md):

1. **The reconciliation grid**: one row per reconciliation in the fixed
   order (cash, AR, AP, deferred revenue, revenue, accruals, prepaid), one
   column per entity, each cell the row's status (`reconciled`, `open`,
   `not checked`, or the row's `follow_up` label). Every entity's seven
   reconciliations keep a status in the reply; none is dropped.
2. **The rows needing a person**: every row open, not checked, or within
   tolerance with its task pending, grouped by entity, with columns
   `| Entity | Reconciliation | GL balance | Comparison balance | Difference | Currency | Status | Reason or follow-up |`,
   amounts right-aligned with 2 decimals and the entity and reconciliation
   on every row.
3. **The full detail** is saved from the close JSON (pass `--out`),
   never retyped:

   ```
   python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/pe_common.py" write-table \
     --out "${CLAUDE_PLUGIN_DATA}/reports/close-manager-reconciliations-<period_id>.csv" \
     --from-json <script JSON> --rows tracker_rows.reconciliations \
     --columns entity_id,type,gl_balance,compare_balance,compare_source,difference,currency,status,reason,follow_up \
     --headers "Entity|Reconciliation|GL balance|Comparison balance|Compared to|Difference|Currency|Status|Reason|Follow-up" \
     --data-dir "${CLAUDE_PLUGIN_DATA}"
   ```

   It prints the saved line; give it beside the grid with the row count
   (`Full reconciliation detail (21 rows): Saved to the plugin data folder (reports/close-manager-reconciliations-FY26-P09.csv), 5 Oct 2026 14:05.`).
   A later close day replaces it. The status note still names every
   unreconciled item in full.

## Two numbers, kept apart

**Materiality** decides what is an exception: a difference above it is open.
**Reconciliation tolerance** decides what may be called reconciled. They are
different numbers, and the materiality floor is never used as a tolerance: a
USD 3,180 difference under a USD 25,000 floor is not reconciled because it is
small. It is not checked until a tolerance is confirmed.

The tolerance is the company's approved reconciliation tolerance
(`portco.policies.reconciliation_tolerance`, or the older
`portco.materiality.recon_tolerance` when the policy is blank), with
`amount`, `currency`, `confirmed_by` and `confirmed_at`, blank by default. It
counts only when confirmed, with a `confirmed_at` on or before the run date.
With none:

- every non-zero difference not above materiality is **not checked**, reason
  "no confirmed reconciliation tolerance", its amount shown;
- the output lists the tolerance as a decision for the controller;
- nothing is reconciled on the floor.

A difference above a confirmed tolerance but not above materiality is not
checked as well, with both numbers stated.

**In plain words, on request.** Asked "what is the tolerance?" or "why is
this still open?", explain both numbers with the company's own values and
who approved them, e.g.: "Materiality decides what counts as an exception:
a difference is flagged when it is over both 5% and USD 25,000, tested
monthly (approved by the CFO, 29 Sep, from the close policy memo of 18 Sep;
always say the period the approved policy tests). The reconciliation tolerance is the difference you accept
as reconciled: USD 10,000 (approved by the controller, 30 Sep). A USD 1,250
difference passes the balance check, but the bank fee behind it is not posted
yet, so the cash task stays open with the cash accountant." With no tolerance set, say so:
"No reconciliation tolerance yet: until the controller sets one, any
difference that is not zero is shown as not checked."

## The materiality test: which one applies

Materiality has a % test and an amount test. Which applies, in order:

1. a test the controller names this run;
2. the **confirmed exception-materiality policy**
   (`portco.policies.exception_materiality`): `combine` says how the tests
   combine (`both`: over both; `either`: over either; `pct_only`;
   `amount_only`). **When it is confirmed, never ask how the tests combine**;
   name the policy in plain words with who confirmed it. The setup may hold
   several tests (monthly or quarterly; consolidated, entity or site):
   reconciliations use the monthly entity test, else the monthly
   consolidated one, and name it ("Monthly entity test"). A setup with one
   test reads it as monthly and consolidated. **A confirmed policy that is
   incomplete is not approved**: how the tests combine is blank, or a % test
   has no base (the GL balance or the comparison balance). It is a decision
   still to make (`policy.remaining_decisions`), named in plain words;
   the amounts are shown, the test is not taken from it;
3. the test recorded in the tracker for this period.

With none of these:

- **Attended**: ask once per period which test applies. Show the answer back;
  record it in the tracker after a yes, with who and when.
- **Unattended**: every non-zero difference is not checked, with its amount
  shown, reason "materiality test not recorded for this period." Both
  thresholds are printed beside it so the reader can judge.

### A policy part still missing: one question, saved once

When `policy.remaining_decisions` names a missing part (the % base, how the
tests combine, a tolerance's amount or currency), an attended run asks
**one question**, `remaining_decisions[].ask.question`, with its options
word for word. For the % base, each option carries its worked example and
says it is saved: "The GL balance (e.g. a 30,000.00 USD difference on a
600,000.00 USD GL balance is 5%); save it for later runs" · "The comparison
balance: bank, subledger or schedule (…); save it for later runs" · "Use
only the 25,000.00 USD amount test this run; nothing saved".

- Choosing a save option is the yes for that one value (the question named
  it and said it is saved): write it to the setup (the `field` beside the
  policy, e.g. its `pct_base`), re-run with the option's `pass` arguments,
  and give **one** saved line for the config with the run's other files.
  Never a second "save this?" ask.
- The "this run" option passes its `pass` arguments and writes nothing.
- Unattended: nothing is asked; the question is listed for a person.

Ask again only when the policy's value or its source changed since it was
confirmed. **The output always states the test applied.** A % test needs to
know which balance it is a % of (the GL balance or the comparison balance);
with none recorded, the % test is not run and the row says so.

## Currency

The difference is in the entity's currency. The materiality floor is in the
policy's currency. When the two differ, close-manager has no exchange rate,
so the item is **unpriced, not converted**: status not checked,
reason "difference in <ccy>, materiality floor in <ccy>, no exchange rate." It
is never converted at an assumed rate and never compared across currencies.

---

## The deferred revenue roll-forward

```
opening + billings − revenue recognized = closing_computed
difference = gl_closing − closing_computed
```

- Every component comes from the ERP for the entity and period. Name each
  source.
- A component that could not be read leaves the roll-forward not computed. It
  is never run with that component at zero, which would produce a difference
  that is entirely an artefact.
- Any non-zero difference is flagged with its amount. Whether it is above
  materiality is a separate question, answered under the test above.
- **No activity is not a pass.** Zero billings and zero revenue recognized in
  the period, on a recurring-revenue business (the setup tracks ARR or
  subscription KPIs) or with a deferred balance carried, is **"no activity:
  can't confirm"**: the deferred revenue row is not checked, and one
  unresolved issue asks the owner to confirm billing and recognition ran.
  It never counts as reconciled, even though it ties.

## Intercompany pairs

With `--intercompany` (one row per pair: what the entity shows as due from
the counterparty, and what the counterparty shows as due to it), the
difference is receivable − payable. It is judged against the **confirmed
intercompany tolerance only**:

- zero, or within that tolerance in the same currency: reconciled;
- above it: open, an unresolved issue that blocks sign-off;
- no confirmed intercompany tolerance: **not checked: no confirmed
  intercompany tolerance**, with the amount shown.

It is never borrowed from the reconciliation tolerance, the materiality
amount or a limit in a checklist. When two documents state different limits
(a close checklist says 10,000, the policy memo 2,500), neither is applied:
the setup asks which holds, and until then the pairs are not checked.

## Complete, evidence missing

A task recorded complete is checked against what should evidence it: the
reconciliations its name covers (a bank reconciliation task covers cash; a
prepaid schedule task covers prepaid), for the entity it names or else every
entity. It is flagged **"complete, evidence missing"** when a covered
reconciliation has no balances read (no bank statement or feed), the GL
balance is unchanged since before the period began (a balances file may carry
`gl_balance_last_changed`), the roll-forward shows no activity, or a
subledger task's subledger is not closed in the signals. The recorded status
is kept; the flag blocks sign-off and is always one of the top actions.

## The revenue reconciliation

Revenue recognized in the GL for the period against the revenue schedule by
contract, for the same period. Without the schedule the row is not checked.
An entity whose other six rows reconcile but whose revenue row is not checked
is `reconciled: not checked`, never `true`: the close-status worked example
shows exactly this case.

---

## Traps

- **Balances at different dates.** A bank feed through the 3rd against a GL read
  on the 5th is not a reconciling difference, it is a window gap. State both
  dates and the exactly two choices; never report the gap as an open item.
- **An entity still booking.** When `journal_entries_booked` is `false`, the GL
  will move. Run what can be run, and say the results may change.
- **A duplicate account in a subledger export.** Two rows for one account with
  different balances is a finding. Surface both; never keep one.
- **A suspected duplicate payment.** Never call it a duplicate. Word it
  "needs verification", with the exact comparison (both records' ids, amounts,
  dates and payees) and the owner action, e.g. "Deposit of USD 32,670 on 12 Sep
  and USD 32,670 on 15 Sep, same customer: needs verification by AR."
- **Different journal references.** Where the close calendar or the GL and the
  comparison carry different journal references for one item, show both and
  label the match **match pending** until a person ties them.
- **A summary row in an export.** Total the detail rows; an export's own total
  line is a convenience, not a source.
