# Contract: the close status

**Emitted by** `close-manager`
**Consumed by** `multi-entity-consolidator`
**Contract version** 2.2

Rules that govern every contract are in [README.md](README.md).

---

## Why this contract exists

close-manager runs first, because it runs daily during close, which is before
a consolidated close can exist. That puts a join between them
that neither skill's own inputs cover: the consolidator's own inputs (entity trial balances, the
entity list, approved mappings, exchange rates, materiality) do not mention the
close at all.

So this contract carries the one thing the consolidator needs from the close
and cannot see in a trial balance: **whether each entity's period is actually
closed and reconciled, and what is still open.** A trial balance pulled on day
3 looks exactly like one pulled on day 10. Without this, a consolidation built
on an entity whose journal entries are still booking reads as final.

The consolidator's rule for an entity that is not closed is Degrades: proceed,
and label that entity's figures provisional.

---

## Fields

### Scope and period

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"2.2"`. A 2.1 payload is still read: the v2.2 fields are optional |
| `portco` | string | Required | Rule 8 |
| `period` | `{period_id, start, end}` | Required | From the fiscal calendar, rule 6 |
| `as_of` | timestamp with zone | Required | When this run read the systems, from the clock in code (rule 6). close-manager runs daily, so the consumer needs to know which day this is |
| `close_day` | integer | Required | Day-N of close, counted from period end in the unit `close_day_basis.unit` names (business days unless the setup's target is the older calendar-day number). A 2.1 payload counted calendar days |
| `close_day_basis` | `{basis, unit, close_day_label, target_day, target_label, holidays}` | Optional | v2.2. `basis` `business` or `calendar`; `close_day_label` e.g. `BD3`; holidays only as supplied in the setup |

### Close progress

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `close_progress` | `{tasks_complete, tasks_total, ratio}` | Degrades | `ratio` = tasks complete ÷ total tasks, from the close calendar |
| `days_to_close` | `{elapsed, target, unit, close_day_label, vs_target}` | Degrades | `target` is null when the config has none; then "vs. target" is not measured. v2.2 adds the unit and a labelled `vs_target`; each day carries its date ("BD12 (16 Oct); target BD8 (12 Oct); 4 business days over"). A payload from before v2.4.1 reads "BD11 vs target BD8, 3 business days late": read either as display text |
| `late_tasks` | list of `{task, owner, day_n_due}` | Required | Present even when empty |
| `blockers` | list of `{entity_id, item, owner, next_action}` | Required | v2.1. Present even when empty. Everything that stops the close from being final: late tasks, open reconciliations, signals that are `false` or `not checked` |
| `blocker_count` | integer | Required | v2.1. The length of `blockers`, from code |
| `counts` | `{late_tasks, unresolved_issues, awaiting_evidence}`, each `{count, ids, blocks_sign_off, needs_review}` | Optional | v2.1. The three counts the reply leads with; they sum to `blocker_count`, and each blocker carries its `id` and `category`. Future-dated sources are one data issue, not one per source |
| `artifacts` | list of `{name, path, sha256}` | Required | v2.1. Present even when empty. Every file this run saved (the tracker, the status note, this payload's earlier revision where replaced), so a reused run can restore them |
| `intercompany` | list of `{pair, entity_id, counterparty_id, description, receivable, payable, difference, currency, status, reason}`, or `not checked` | Optional | v2.2. Judged against the confirmed intercompany tolerance only (`portco.policies.intercompany_tolerance`); with none confirmed a non-zero difference is `not checked` with the reason "no confirmed intercompany tolerance". Never the reconciliation tolerance or materiality. `not checked` when no intercompany balances were supplied |
| `scope` | `{tasks, entities, reconciliations, reconciliations_by_status, intercompany_pairs, rollforwards, label}` | Optional | v2.2. What the counts cover |
| `evidence_flags` | list of `{task, owner, recorded, problems}` | Optional | v2.2. Tasks recorded complete whose evidence is missing or contradicts them ("complete, evidence missing"); each is also a blocker |
| `period_lock` | `{value, source, as_of}` | Optional | v2.1. Whether the ERP period is locked, as read: `value` is `true`, `false` or `not checked`, `source` the system and how it was read |

### Per entity

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `entities[].entity_id` / `entity_id_verbatim` | string | Required | Rule 4 |
| `entities[].signals.subledgers_closed` | `true`, `false` or `not checked` | Required | `not checked` when no connector or export could be read. Never `false` by default |
| `entities[].signals.bank_feeds_in` | `true`, `false` or `not checked` | Required | As above |
| `entities[].signals.journal_entries_booked` | `true`, `false` or `not checked` | Required | As above |
| `entities[].signals_source` | list of `{system, via, as_of}` | Required | One row per system read for this entity's signals (the ERP, and Ramp where read). `via` is `connector` or `export`. Rule 7 |
| `entities[].period_closed` | `true`, `false` or `not checked` | Required | `true` only when all three signals are `true`. `false` when any is `false`. Otherwise `not checked`. This is the plugin's definition of "closed" |
| `entities[].reconciliations` | list | Required | One row per reconciliation close-manager runs: cash, AR, AP, deferred revenue, revenue, accruals, prepaid. Each: `type`, `gl_balance`, `compare_balance`, `compare_source`, `difference`, `currency`, `status` (`open`, `reconciled` or `not checked`), `reason` (why, when `not checked`). A balance within tolerance whose close task is still open stays `reconciled` here; close-manager shows it to people as "Balance within tolerance; … pending (<owner>)". v2.1: a non-zero difference is `reconciled` only within a confirmed reconciliation tolerance (`portco.policies.reconciliation_tolerance`, or its alias `portco.materiality.recon_tolerance`, per [onboarding-config.md](onboarding-config.md) "Policies"); with none confirmed it is `not checked` with the reason "no confirmed reconciliation tolerance" |
| `entities[].deferred_revenue_rollforward` | `{opening, billings, revenue_recognized, closing_computed, gl_closing, difference, flagged, no_activity, reason}` | Degrades | Opening + billings − revenue recognized = closing; a difference to the GL is flagged. v2.2: zero billings and zero recognition on a recurring business sets `no_activity: true` and `flagged: "no activity: can't confirm"`; the deferred revenue reconciliation is then `not checked`, never `reconciled` |
| `entities[].reconciled` | `true`, `false` or `not checked` | Required | `false` when any reconciliation is `open`. `true` only when every one is `reconciled`. Otherwise `not checked` |
| `entities[].open_items` | list of `{type, difference, currency}` | Required | Every reconciling difference above materiality. Present even when empty |
| `materiality` | `{variance_pct, dollar_floor, currency}`, plus v2.2 `intercompany_tolerance` and `intercompany_tolerance_status` | Required | The threshold the open items were judged against, copied from the config's approved exception materiality (`portco.policies.exception_materiality` `pct`, `amount`, `currency` as `variance_pct`, `dollar_floor`, `currency`; or the alias `portco.materiality`) |

---

## What is deliberately not on this contract

- **Whether to consolidate.** That is the consolidator's decision, on its own
  output. close-manager reports the state; it does not clear an entity for
  consolidation.
- **The trial balances.** The consolidator pulls them itself, per its own
  step 1. Carrying them here would make two copies that can disagree.
- **The status note.** It is close-manager's own draft for people, not a
  payload. Everything the consumer needs from it is in the fields above.

---

## Worked example

Day 5 of the August close. The US entity is done; the UK's journal entries are
still booking; Add-on Co has differences that cannot yet be judged.

```yaml
contract: close-status
contract_version: "2.2"
portco: "Example Co"
period: {period_id: FY26-P08, start: 2026-08-01, end: 2026-08-31}
as_of: 2026-09-05T07:30:00-06:00
close_day: 5

close_progress: {tasks_complete: 31, tasks_total: 38, ratio: 0.816}
days_to_close: {elapsed: 5, target: null}
late_tasks:
  - {task: "Intercompany confirmations", owner: "Senior accountant", day_n_due: 5}
blockers:
  - {entity_id: null, item: "Intercompany confirmations late (due day 5)", owner: "Senior accountant", next_action: "Send confirmations to EX-UK and AO-CA"}
  - {entity_id: EX-UK, item: "journal_entries_booked false", owner: "UK controller", next_action: "Finish booking August journals"}
  - {entity_id: AO-CA, item: "AR and AP reconciliations not checked: no exchange rate", owner: "Senior accountant", next_action: "Supply the August CAD rate"}
blocker_count: 3
artifacts:
  - {name: "close tracker", path: "trackers/close-manager.xlsx", sha256: "5d41402abc4b2a76b9719d911017c592ae2f3b6c1d0e9f8a7b6c5d4e3f2a1b0c"}
period_lock: {value: "not checked", source: "netsuite, no period-lock field read", as_of: 2026-09-05T07:30:00-06:00}

materiality: {variance_pct: 0.05, dollar_floor: 50000, currency: USD}

entities:
  - entity_id: EX-US
    entity_id_verbatim: "Example Co Inc."
    signals: {subledgers_closed: true, bank_feeds_in: true, journal_entries_booked: true}
    signals_source: [{system: netsuite, via: connector, as_of: 2026-09-05T07:28:00-06:00}]
    period_closed: true
    reconciliations:
      - {type: cash, gl_balance: 6120400, compare_balance: 6120400, compare_source: "bank feed", difference: 0, currency: USD, status: reconciled}
      - {type: revenue, gl_balance: 8200000, compare_balance: null, compare_source: "revenue schedule by contract — not supplied", difference: null, currency: USD, status: "not checked"}
      # AR, AP, deferred revenue, accruals, prepaid: reconciled, omitted here for length
    deferred_revenue_rollforward: {opening: 9840000, billings: 2310000, revenue_recognized: 2160000, closing_computed: 9990000, gl_closing: 9990000, difference: 0, flagged: false}
    reconciled: "not checked"
    open_items: []

  - entity_id: EX-UK
    entity_id_verbatim: "Example Co UK Ltd"
    signals: {subledgers_closed: true, bank_feeds_in: true, journal_entries_booked: false}
    signals_source: [{system: sage_intacct, via: export, as_of: 2026-09-04T23:00:00+01:00}]
    period_closed: false
    reconciliations:
      - {type: cash, gl_balance: 1834200, compare_balance: 1834200, compare_source: "bank feed (export)", difference: 0, currency: GBP, status: reconciled}
      # AR, AP, deferred revenue, revenue, accruals, prepaid: one row each, run where balances could be read, omitted here for length. Journal entries are still booking, so these may move
    deferred_revenue_rollforward: null
    reconciled: "not checked"
    open_items: []

  - entity_id: AO-CA
    entity_id_verbatim: "Add-on Co Corp."
    signals: {subledgers_closed: true, bank_feeds_in: true, journal_entries_booked: true}
    signals_source: [{system: business_central, via: connector, as_of: 2026-09-05T07:29:00-06:00}]
    period_closed: true
    reconciliations:
      - {type: AR, gl_balance: 1482300, compare_balance: 1420000, compare_source: "AR subledger", difference: 62300, currency: CAD, status: "not checked", reason: "difference in CAD, materiality floor in USD, no exchange rate: unpriced, not converted"}
      - {type: AP, gl_balance: 640150, compare_balance: 588900, compare_source: "AP subledger", difference: 51250, currency: CAD, status: "not checked", reason: "difference in CAD, materiality floor in USD, no exchange rate: unpriced, not converted"}
      # cash, deferred revenue, revenue, accruals, prepaid: one row each, omitted here for length
    deferred_revenue_rollforward: null
    reconciled: "not checked"
    open_items: []
```

Note three things. EX-US is closed but its `reconciled` is `not checked`,
because the revenue reconciliation could not run without the revenue schedule
by contract, which was not supplied; that is not the same as reconciled. EX-UK's
signals come from an export a day older than the others, and the consumer says
so. Add-on Co's differences are in CAD and the materiality floor is in USD.
close-manager has no exchange-rate input, so it cannot tell whether
CAD 62,300 is above a USD 50,000 floor. It leaves both items unpriced, not
converted, marks them `not checked` with the reason, and does not call them open
or reconciled. The floor is applied only in its own currency.

---

## Missing behavior for the consumer

| Situation | What `multi-entity-consolidator` does |
|---|---|
| No close status at all (run on its own, or close-manager not run) | Degrades. Consolidate, and say at the top that the close state of each entity is not checked |
| `period` differs from the period being consolidated | Required. Blocks: a close status for another period says nothing about this one |
| An entity in the config has no row | Degrades. That entity's close state is not checked, and the output says so for that entity |
| `period_closed` is `false` | Degrades. Consolidate, label that entity's figures provisional, and name the signal that is `false` |
| `period_closed` is `not checked` | Degrades. As above, naming the signal that was not checked |
| `open_items` not empty | Degrades. Carry each open item into the exceptions report with its entity and amount |
| `reconciled` is `not checked` | Degrades. Say which reconciliation did not run and why. Never report it as reconciled |
| `as_of` older than the trial balance pull | Degrades. State both dates; the status may be behind the balances |
| Any `signals_source` row has `via` `export` | Degrades. Name that export and its "as of" date in the sources block |
| `blockers` not empty | Degrades. Repeat each blocker with its owner; the consolidation is provisional while any stands |
| `blockers` or `artifacts` absent (a payload older than v2.1) | Degrades. Say the close's blockers were not recorded; never read the absence as no blockers |
| `blocker_count` differs from the length of `blockers` | Required. Blocks: the payload is inconsistent; re-run close-manager |
| A reused close (the consumer found the inputs' digests unchanged) | Restore `blockers`, `artifacts`, owners and next actions from the saved file in full, and say "reused run <id> of <date>" |
| `period_lock` absent | Optional |
| `close_day_basis` absent (a 2.1 payload) | Optional. `close_day` counted calendar days; say "calendar day N" |
| `intercompany` is `not checked`, or a pair is `not checked` | Degrades. The consolidator matches pairs itself; it never reads a close-manager "not checked" as agreed |
