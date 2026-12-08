# The close tracker

Load this at Steps 2, 3 and 9.

**Path:** `${CLAUDE_PLUGIN_DATA}/trackers/close-manager.xlsx`, per
[../../../shared/state-location.md](../../../shared/state-location.md). In a
reply it is "the close tracker in the plugin data folder".

It is the **one durable close tracker**: owners, due dates, status, evidence
and last update for every task, plus each run's signals, reconciliations and
progress. It is read at the start of each run and updated at the end, so a
rerun, in this chat or a fresh one, picks up where the last one stopped.
The close-status file is not a second tracker: it is
the consolidator's input, shown only as an admin export on request.

---

## Tabs

| Tab | One row per | Columns |
|---|---|---|
| `checklist` | Close-calendar task, per period | `period_id`, `task`, `owner`, `day_n_due`, `status` (`complete`, `not complete`, `not checked`), `status_source` (who recorded it, and when), `late`, `due_date`, `evidence`, `last_update` |
| `signals` | Entity × system read, per close day | `period_id`, `close_day`, `entity_id`, `entity_id_verbatim`, the three signals, `period_closed`, `system`, `via`, `as_of`, `close_day_unit` |
| `reconciliations` | Entity × reconciliation, per close day | `period_id`, `close_day`, `entity_id`, `type`, `gl_balance`, `compare_balance`, `compare_source`, `difference`, `currency`, `status`, `reason`, `close_day_unit`, `follow_up` (the one label for a balance within tolerance whose task is still open; intercompany pairs are rows too, type `intercompany with <counterparty>`) |
| `settings` | Period | `period_id`, `materiality_test` (as the controller stated it), `recorded_by`, `recorded_at` |
| `runs` | Run | `period_id`, `close_day`, `as_of`, `tasks_complete`, `tasks_total`, `ratio`, `attended` (`yes` or `no`), `close_day_unit`, `blocker_count`, `late_tasks`, `unresolved_issues`, `awaiting_evidence`, `reconciliations`, `intercompany_pairs` |

`due_date` is the date of `day_n_due` in the setup's unit: business day N
after period end (BD5), or N calendar days for an older setup.
`close_day_unit` is `business days` or `calendar days`; **a row with no unit
was written when close days were always calendar days**, so a BD3 run is not
the same close day as an older "3". `evidence` is
where the status came from (the tracker, a close-calendar export with its as
of date, or a person in chat). `last_update` is the date of that status
record. A tracker written before these columns existed keeps its own
header: the missing names are added to the right of each tab's header row,
as described in the write steps below.

---

## Task status

Task status comes only from what a person recorded:

- A status recorded on an earlier run carries forward with its source. **An
  owner-confirmed status, and an approval recorded as a task's completion,
  survive a fresh chat**: they are read from this file, never asked again.
- An attended run asks the owner's status for each unrecorded task, **one task
  at a time**, shows it back, and records it after a yes ("Update task").
- An unattended run leaves an unrecorded task `not checked`.
- **A status column in an export is a source.** A close-calendar export that
  carries its own status is cited with its as of date, like any export. A
  status dated after the reporting cutoff is not used: it is future-dated, per
  [../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md).
  A tracker status whose recorded date is after the cutoff is treated the
  same way. Of the records left, the latest-dated wins; the tracker wins a tie.

A task is never marked complete because a related signal is `true`, or
because its reconciliation passed. A balance within tolerance and an open task
are shown side by side, with one label in every view: "Balance within
tolerance; 1,250.00 USD bank fee posting pending (Senior accountant)" (`follow_up`).

**A recorded completion that depends on an open task** keeps its status: the
sign-off review card marks it for revalidation (see SKILL.md Step 9). "Confirm
dependency resolved" records the open task's own status, with its evidence,
after a yes. Nothing removes the recorded approval.

## Since the last run

The script compares this run with the latest earlier run in `runs` for the
period, and with that run's `reconciliations` rows: progress then and now,
reconciliations that changed status, those unchanged, those checked for the
first time, and task statuses recorded since (from an export or a person this
run). **Every count that changed is explained** (`count_changes`): "Unresolved
issues: 4 at BD2, 5 now (+1): +1 PL-US AP: not checked then, open now",
with tasks that became past due and tasks recorded complete since. A change
the tracker can't trace (signals, roll-forwards, sign-off reviews, dated
sources) is named as such, never left unexplained; an earlier run that did
not record its counts says so. When the previous run counted in another unit,
the summary says both. The reply puts it under **"Since the last run"** in a
few lines. With no earlier run: "No earlier run recorded for <period>."

## Late

A task is late when the close day is past its `day_n_due`, that is
`close_day > day_n_due` strictly, in the same unit, and its status is not
`complete`. A task due on BD5 is not late on BD5. A `not checked` task past due is shown
as late-or-unknown. `scripts/close.py` applies this; it is never re-derived by
hand.

---

## Idempotency

A re-run for the same period and close day **replaces** that day's rows in
`signals`, `reconciliations` and `runs`. It never appends a second set. Earlier
close days stay as history.

A re-run always recomputes: it runs `scripts/close.py` again on the current
inputs. There is no cached outcome and no reuse of an earlier run's result,
even when nothing changed. The blocker count reported is this run's
`blocker_count`.

**If `import openpyxl` fails**, never stop there and never hand-write the
workbook. In order:

1. Install it into a scratch venv, if the session allows installs:
   `python3 -m venv <scratch>/v && <scratch>/v/bin/pip install -q openpyxl`
   (or `python3 -m pip install --user openpyxl`), and run the write below
   with that interpreter.
2. If no install is allowed or it fails, write the **CSV form** of the
   tracker: one file per tab, `${CLAUDE_PLUGIN_DATA}/trackers/close-manager-<tab>.csv`,
   with the tab's header from the Tabs table and this run's rows, written
   with Python's `csv` module (never string joining), and the same
   replace-this-close-day and read-back checks as steps 2 to 5. Leave the
   `.xlsx` untouched. Say so in the reply: "Close tracker workbook not
   updated: the spreadsheet library is not available here. This run's rows
   are saved as CSV files beside it; a later run folds them into the
   workbook." A later run that finds these CSV files folds their rows into
   the workbook and removes nothing else.

Report the tracker as **not updated** only when both fail.

Write the workbook in these steps, in code, with openpyxl:
1. `load_workbook` the existing file. For each tab, read its header row (row
   1) into a list of column names; that list is the tab's fixed width. A new
   file gets the headers in the Tabs table above, in that order. **An
   existing header missing any column in the Tabs table** (`due_date`,
   `evidence`, `last_update` in `checklist`; `close_day_unit` and the count
   columns elsewhere): append the missing names to the right of row 1, in the
   table's order, before anything else; the header list (and width) is then
   the extended one, and every existing row's new cells are empty.
2. In `signals`, `reconciliations` and `runs`, delete the rows whose period,
   `close_day` and `close_day_unit` equal this run's (an empty unit is
   calendar days).
3. Build every row this run writes as a dict keyed by header name, then turn
   it into a full fixed-width record with `[row.get(h) for h in header]`.
   Every column gets a cell, in its header's position: an empty value is
   written as `None` in its own column, never skipped, never closed up. Never
   build a row by joining or filtering its values. Numbers go in as numeric
   cells.
4. Append those records. In `checklist`, change a task row only by writing
   the named cells (`status`, `status_source`, `late`, `due_date`,
   `evidence`, `last_update`) by their header's column index; never rewrite
   the row from a shortened list.
5. Save, re-open, and verify in code, for every tab:
   1. the row count is what steps 2 to 4 imply;
   2. every data row has exactly the header's number of columns (count with
      `max_col` set to the header width, empty cells included);
   3. every row this run wrote reads back equal to its record from step 3,
      cell by cell, `None` included;
   4. every row this run did not write reads back equal to what step 1 read
      (in `checklist`, compare the columns step 1 read; the cells step 1
      added are empty).
   Any check that fails: restore the file read in step 1, and report the
   tracker as **not updated** with the tab and row that failed. Never report
   a tracker update that did not pass.

Never hand-write sheet XML or a CSV/TSV by string joining (the CSV form above is written with the `csv` module). Never rebuild,
retype or re-derive earlier close days' rows: they stay exactly as read.

Example: a `checklist` row with no `status_source` is the record
`FY26-P09 | Deferred revenue roll-forward | Revenue accountant | 4 | not checked | (empty) | late-or-unknown | 2026-10-04 | (empty) | (empty)`.
Written one column short, `late-or-unknown` slides into `status_source`: that
is the defect step 5.2 catches.

## A missing tracker

Say so and start a new file. No task is complete, and nothing is reconciled,
because the file is absent: the first run has no history because none was
recorded, not because there was none.

## The saved line

After the write and read-back pass, the reply closes the save outcome
first, per [../../../shared/state-location.md](../../../shared/state-location.md)
("The save confirmation"), from the close JSON's `save_confirmation`:

> September close tracker updated.
> Open close tracker: [close-manager.xlsx](/Users/…/trackers/close-manager.xlsx)
> multi-entity-consolidator reuses these September close findings.
> Saved the close tracker and the close status for the consolidation: Saved to the plugin data folder (trackers/close-manager.xlsx, handoffs/close-status-FY26-P09.yaml), 5 Oct 2026 14:05.

The link is the tracker's full local path in the plugin data folder (never
the variable name, never an upload or a copy to SharePoint, OneDrive or
Drive). The saved line is last, word for word; the time is the save time
from the clock. A tracker that was not updated is not in the line and has
no open link: the outcome is `tracker_not_updated_outcome`.
