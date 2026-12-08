# The close script: how to run it and what it prints

Load this at Step 8.

`scripts/close.py` computes every status and figure this skill reports: the
checklist and its late list, close progress, days to close, each entity's
signals and period lock, the seven reconciliations, the deferred revenue
roll-forward, the revenue schedule total, the controller update (reporting
cutoff, completion, deadline risk, the three counts and the priority
actions), the sign-off review cards, "since the last run" and the blocker
list. It uses the
Python standard library only and Decimal arithmetic, and it reads the close
tracker without writing it. Apart from `executed_at` (the clock), the same
inputs give the same output every run. Figures are quoted from its JSON, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

```
python3 "${CLAUDE_PLUGIN_ROOT}/skills/close-manager/scripts/close.py" [options]
python3 "${CLAUDE_PLUGIN_ROOT}/skills/close-manager/scripts/close.py" --selftest
```

The script sits in `scripts/` beside SKILL.md, so a session without
`${CLAUDE_PLUGIN_ROOT}` runs it from the skill folder's own path.

---

## Options

| Option | What to pass | When absent |
|---|---|---|
| `--config` | `${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml` | Required |
| `--period` | The `period_id` being closed | Required |
| `--run-date` | The date the run is for, only when the user states one | Today, from the system clock |
| `--close-day` | Only when the user names the close day, in the setup's unit | Business days from period end to the run date (calendar days for an older setup; see below) |
| `--tracker` | `${CLAUDE_PLUGIN_DATA}/trackers/close-manager.xlsx` | A missing file is no history: every task not checked |
| `--signals` | Each completion-signals export (`entity_id`, `system`, `via`, `as_of`, then `*_subledger_closed` or `subledgers_closed`, `bank_feed_in` or `bank_feeds_in`, `journal_entries_booked` or `journals_booked` with `journals_expected`; optional `period_lock` or `period_closed`) | Every signal not checked |
| `--ramp` | The Ramp close status (`entity_id`, `period_id`, `accounting_sync_status`, `last_sync_at`) | Ramp not read |
| `--recons` | Reconciliation balances (`entity_id`, `reconciliation`, `gl_balance`, `compare_balance`, `compare_source`, `currency`) | Every row not checked |
| `--rollforward` | Roll-forward inputs (`entity_id`, `period_id`, `opening_deferred_revenue`, `billings`, `revenue_recognized`, `gl_closing_balance`, `currency`) | Roll-forward not computed |
| `--revenue-schedule ENTITY=PATH` | The revenue schedule by contract, as supplied | That entity's revenue row not checked, "revenue schedule by contract not supplied" |
| `--status-export` | A close-calendar export with `task`, `status` and `as_of` | Statuses from the tracker only |
| `--task-status "TASK=STATUS"` | A status a person gave and confirmed this run (`complete` or `not complete`), with `--task-status-source` | Tracker or export status |
| `--intercompany` | Intercompany balances (`entity_id`, `counterparty_id`, `receivable`, `payable`, `currency`; optional `description`, `period_id`), one row per pair | Intercompany pairs not checked: no intercompany balances supplied (no blocker) |
| `--live-connector` | `netsuite` or `business_central`, when that ERP's connector answered this run; repeat per system | Every entity's ERP read by export |
| `--materiality-test` | `dollar_floor`, `pct`, `both` or `either`, only when the controller names it this run | The confirmed materiality policy's `combine`; else the test recorded in the tracker's `settings` tab; none of these leaves non-zero differences not checked |
| `--pct-base` | `gl_balance` or `compare_balance`, as the controller said | The policy's `pct_base` when it has one; else a % test cannot run: not checked |
| `--attended` | When a person is at the keyboard | `attended: no` on the runs row |
| `--handoff-out` | `${CLAUDE_PLUGIN_DATA}/handoffs/close-status-<period_id>.yaml` | The payload is printed, not saved |
| `--out` | A path to keep a copy of the JSON | stdout only |

Never pass a value nobody supplied. A missing input is reported as missing.

## The rules it applies

- **Close days and their unit** come from `pe_common.close_day_basis`:
  business days (BD1 is the first Monday-to-Friday day after period end;
  holidays only when the close cadence lists them) unless the target came
  from the older days-to-close number, which counts calendar days. Due dates,
  late counts, deadline risk, evidence age and "vs. target" all use that unit
  and say it, and each day carries its date: `days_to_close.vs_target` reads
  "BD12 (16 Oct); target BD8 (12 Oct); 4 business days over" or "calendar
  day 15 (15 Oct); target calendar day 8 (8 Oct); 7 calendar days over";
  `source_coverage[].vs_cutoff` reads "9 business days before the cutoff".
  `calendar_note` says once how days are counted ("Business days are
  Mon–Fri; no holidays supplied", or the holidays supplied).
- **Intercompany** pairs use the confirmed intercompany tolerance only; with
  none, a non-zero difference is not checked (see
  [reconciliations.md](reconciliations.md) "Intercompany pairs").
- **No activity** in the deferred revenue roll-forward on a recurring
  business is an unresolved issue, never a pass.
- **Complete, evidence missing**: a task recorded complete whose evidence is
  missing or contradicts it is an unresolved issue that blocks sign-off, and
  one such action always reaches `top_actions` (`kind: "complete, evidence
  missing"`), grouped with the checks it should have covered.
- **ERP first** (`erp_first`): per entity, whether its ERP is read through a
  live connector (with what it supplies) or by export, and the only things to
  ask a person for.
- **Late** is `close_day > day_n_due`, strictly, and status not complete. A
  task due today is not late. Not checked and past due is late-or-unknown.
- **Policies** are read from `portco.policies` (`pc.policy`), the older
  `portco.materiality` fields standing in where a policy is blank. A confirmed
  exception-materiality policy sets the test from its `combine`
  (`both`, `either`, `pct_only` → `pct`, `amount_only` → `dollar_floor`) and
  its `pct`, `amount` and `currency`; nobody is asked how the tests combine.
  An unconfirmed one supplies the amounts only, and the run is labelled
  `policy_pending`. `policy` in the output names the test, its basis
  (`named this run`, `approved policy` or `recorded in the tracker`) and the
  policy as read.
- **Reconciled** needs a zero difference, or a difference within a confirmed
  reconciliation tolerance in the same currency. With no confirmed
  tolerance, a non-zero difference not above materiality is not checked: "no
  confirmed reconciliation tolerance" (see
  [reconciliations.md](reconciliations.md)). **Open** is above materiality
  under the test that applies.
- **Future-dated** inputs: a signal row, status, setting or file whose as of
  date (an `as_of` column, a recorded date, or a date in the file name) is
  after the run date is not used and is listed in `future_dated`. A file whose
  only date is its modified time is used, flagged in `future_dated`, and the
  figures are provisional. Per
  [../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md)
  (Future-dated is not current).
- **Period lock** is reported as `period_lock {value, source, as_of}` per
  entity. It is never one of the three signals and never sets
  `period_closed`.
- **Blockers** are recomputed every run and listed once each, in three
  counts:
  - **late tasks** (`T1`…): late tasks (block sign-off) and late-or-unknown
    tasks (need review before sign-off);
  - **unresolved issues** (`I1`…): entities whose period is `false` (block),
    open reconciliations and intercompany pairs (block), "complete, evidence
    missing" (block), a roll-forward that does not tie or shows no activity, a
    sign-off review card, and **all future-dated sources together as one data
    issue** (these need review);
  - **checks awaiting evidence** (`E1`…): not-checked reconciliations and
    intercompany pairs, an entity whose period is not checked, a roll-forward
    not computed (need review).
  `blocker_count` is the total of the three counts, and equals the length of
  `blockers`. The `headline` leads with what blocks sign-off and its owners
  ("7 items block sign-off; owners: AP lead (3), Senior accountant (2), …"), then
  the review count, then the three counts by category with the total ("14
  entries in the blocker list, 8 issues once related entries are grouped").
  `issue_groups` is every group of related entries (the grouping the
  priority actions use: entries under one open close-calendar task, or a task
  recorded complete with the checks it should have covered), most
  consequential first, each `{id, item_ids, owner, related_task, sign_off,
  issue}`; `issue_count` is their number. Every entry is in exactly one group. Each blocker keeps `{entity_id, item, owner, next_action}` and
  adds `id`, `category`, `sign_off` (`blocks sign-off` or `needs review before
  sign-off`), `plain`, `business_impact`, `decision_required`, `owner_basis`,
  `related_tasks`, `due_day`, `due_date` and `evidence` (`source` or
  `source_file`, `source_line`, `entity_id`, `period_id`, `source_date`,
  `record_ids`, `match`, `older_than_cutoff`). An owner beside a
  reconciliation or entity is the owner of the close-calendar task matched by
  name (`owner_basis` says so); with no match it is empty and the controller
  assigns one.
- **Sign-off review**: a task recorded complete while a task it depends on is
  still open (named in the close calendar's `depends_on`, else an earlier-due
  task that is not complete) gets a card in `sign_off_reviews`. Its recorded
  status is kept; the card marks it for revalidation. The reply shows each
  card with the approved output, the open task it depends on, the affected
  revision, the decision owner and the required action, and the options
  **Confirm dependency resolved** or **Request package review** with the
  evidence each needs. A package review request is a draft the controller
  sends.
- **Matching records**: a balances file may carry `record_ids`, `gl_ref`
  (or `gl_journal_ref`, `journal_ref`) and `compare_ref` (or `calendar_ref`,
  `bank_ref`). Two different references give `match pending`; none gives the
  file line as the record locator.

## What it prints

One JSON object.

| Field | Use |
|---|---|
| `executed_at`, `run_date`, `run_date_basis` | The clock time of this run, and the date it ran for |
| `sources`, `future_dated` | Sources block; future-dated ones first |
| `provisional_reasons`, `findings` | Carry into the reply and the "awaiting a person" list |
| `figures` | The figures block rows: `figure`, `value`, `display`, `computed_from`, `source`, `filter` |
| `checklist`, `late_tasks`, `late_or_unknown_tasks`, `close_progress`, `days_to_close` | Steps 3 and 8 |
| `signals` | Per entity: the three signals, `period_closed`, `period_lock`, `signals_source` |
| `reconciliations`, `deferred_revenue_rollforward`, `revenue_schedule_totals` | Steps 5 and 6 |
| `controller_update` | What the reply leads with: `reporting_cutoff`, `completion`, `deadline_risk`, `headline`, `counts`, `top_actions` |
| `reporting_cutoff` | `date`, `display`, `basis`, `scenario_date` (true when the stated run date is not the clock's date) and `label` ("Scenario date: …" or "Reporting cutoff: …") |
| `source_coverage`, `older_evidence` | Each source's as of date, what it supports and how it sits against the cutoff; the ones dated before it |
| `headline`, `counts` | The blocker total split into the three counts, each with its item ids and how many block sign-off or need review |
| `late_task_count`, `unresolved_issue_count`, `awaiting_evidence_count` | The three counts; they add up to `blocker_count` |
| `top_actions` | The priority actions: up to three, most consequential first: items grouped under their open close-calendar task, each with `issue`, `business_impact`, `owner`, `owner_basis`, `due_date`, `decision_required`, `sign_off`, `older_evidence` |
| `issue_groups`, `issue_count` | Every group of related entries, and how many (see Blockers above) |
| `coverage_by_entity` | One plain line per entity: what was received and what is still needed to reconcile ("SC-UK: trial balance received; still needed to reconcile: bank statement or bank feed (cash)") |
| `first_use_terms` | The short explanation of GL, TB, accrual and deferred revenue to give on first use |
| `save_confirmation` | `outcome` ("September close tracker updated"), `open_link_label`, `next_step` ("multi-entity-consolidator reuses these September close findings") and `tracker_not_updated_outcome`, for the save confirmation before the saved line |
| `deadline_risk` | `level` (`behind`, `at risk`, `on track`), the last calendar day and date, and a plain `summary` |
| `sign_off_reviews` | One card per recorded completion that depends on an open task: `approved_output`, `depends_on`, `affected_revision`, `decision_owner`, `required_action`, `options`, `evidence_required` |
| `balance_follow_ups` | Rows within tolerance, each with its `line`: "Balance within tolerance; 1,250.00 USD bank fee posting pending (Senior accountant)" when the entity's related task is open, else "…; related tasks recorded complete" |
| `since_last_run` | The previous run (with its unit), a plain `summary`, reconciliations changed or unchanged, task statuses recorded since, and `count_changes`: each count that changed, then and now, with `because` lines naming what moved it. A tracker row with no unit was written in calendar days |
| `scope` | What the counts cover: tasks, reconciliations (per entity × entities, by status), intercompany pairs, roll-forwards, and a plain `label` |
| `intercompany`, `evidence_flags`, `erp_first`, `close_day_basis` | The intercompany pairs; the tasks flagged "complete, evidence missing"; the ERP-first plan; the day unit, close day label and target |
| `policy` | The materiality test applied, its basis and source, the reconciliation and intercompany tolerance status, the approved policies as read, and `remaining_decisions` (a policy set but incomplete, with what is missing in plain words, and `ask`: the one question with its options, per [reconciliations.md](reconciliations.md) "A policy part still missing") |
| `blockers`, `blocker_lines`, `blocker_count` | This run's blockers (fields above), and the same as one line each; `blocker_count` is the total of the three counts |
| `close_status` | The close-status payload, in contract shape, with `blockers`, `blocker_count` and `artifacts`, plus `late_task_count`, `unresolved_issue_count`, `awaiting_evidence_count`, `blocks_sign_off_count`, `reporting_cutoff` and `sign_off_reviews` |
| `tracker_rows` | Full records by header name for the tracker write in Step 9 |

Reconciliation rows also carry `balance_check`, `related_tasks`,
`evidence`, `follow_up` (the one label for a balance within tolerance whose
task is still open, else null) and `display_status` (that label, else the
status). The `status` stays `reconciled` in the close status. The same
label is the tracker's and the report's `follow_up` column, the figures
row's filter and the "since the last run" line. Money values are exact strings; `display` carries the same value formatted.
Absent values are the literal strings `not checked`, `not measured` or `not
computed`, never `0`.

With `--handoff-out`, the payload is written with its release envelope and
read back, per
[../../../shared/release-envelope.md](../../../shared/release-envelope.md):
for a `.yaml` path, the envelope is a top-level `envelope:` block above the
payload fields, written as JSON (which a YAML reader also reads); for a
`.json` path, `pe_common.write_json`. Its release state is `review_only` when
there is any blocker, else `draft`. `saved_line` then holds the one saved
sentence for that file, with the save time.

## When it fails

A bad or missing input exits with code 2 and one line on stderr
(`close.py: ERROR: ...`), and prints nothing on stdout. Report that line, say
no figures were computed, and stop. Do not fall back to computing by hand.
