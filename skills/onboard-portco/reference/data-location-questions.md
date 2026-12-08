# Where each module's sources live

Loaded at Step 4, for the modules the CFO chose (see the module-to-groups map
in [cfo-interview.md](cfo-interview.md)). First look for each source the
module needs in what setup already has: the onboarding workbook, the fund's
file, the saved setup and the connected files platform. **Ask where a source
lives only when none of those says.** Then read it, show it in the Documents
section review, and ask only what the document did not answer. Never ask the
CFO to recite what a document already says.

## The question

Open with what it unlocks (from the Unlocks column of
[cfo-interview.md](cfo-interview.md)), then ask with AskUserQuestion:

> *"For <what it unlocks>: where does <the source> live?"*
>
> - SharePoint or Drive folder
> - Upload it here
> - We don't have one

The free-text "Other" slot takes a path, or Skip. A folder answer asks for
the path (free text). "We don't have one" and Skip both record `null` and
add the field to `meta.blank_fields`.

## What happens to the answer

1. **Record the location** in `meta.source_documents[].location`, with `name`,
   `path`, `layer: portco` and `captured_at`. An upload's location is
   `upload`.
2. **Read it and show it in the Documents section review** (name, where it
   is, modified date), confirmed with the rest of the section, per
   [section-review.md](section-review.md). Only a file with a reason to doubt
   it gets its own question: *"Found '<name>', modified <date>. Is this the
   latest?"* (Yes / There's a newer one / Wrong file). Record
   `modified_at_capture` only for a file the CFO confirmed. With no live files
   connector, the location is recorded as `not checked`, never as found.
3. **Fill what the document answers** and show it in its section review (a
   close task in Calendars, an entity in Entities). A verbatim definition (a
   covenant, a stage's criteria) is confirmed on its own. Then ask only for
   the fields the document left blank.

## By module

| Module | Source | Config field it fills |
|---|---|---|
| Company basics | Legal entity list (or the ERP, when live) | `portco.entities` |
| Company basics | Fiscal calendar | `portco.fiscal_calendar` |
| Month-end close | Close calendar spreadsheet (task, owner, day-N due) | `portco.close_calendar` |
| Month-end close | Close policy memo, or the policy tab of the onboarding workbook | `portco.policies` (through the policy review) |
| Month-end close | ERP exports, for each export-read ERP | `portco.export_folders.<system>` |
| Lender reporting | Credit agreement and every amendment | `portco.credit_agreement` |
| Lender reporting | Add-back schedule with support | `portco.add_backs` |
| Lender reporting | Payroll export (Workday or ADP) | `portco.export_folders.<system>` |
| Board and fund reporting | Add-back schedule with support | `portco.add_backs` |
| Board and fund reporting | The portco's ARR definition, regions, segments, product lines | `portco.company_definitions` |
| Board and fund reporting | Headcount export (Workday or ADP) | `portco.export_folders.<system>` |
| Collections | Dunning policy | `portco.dunning_cadence` |
| Collections | AR tool export; collections inbox export | `portco.export_folders.<system>` |
| Revenue and customers | Call guides, per sales team | `portco.sales_methodology[].call_guides`, and the `criteria_by_stage` map read from them |
| Revenue and customers | Customer success playbook (benchmarks, cadence, weights) | `portco.health` |
| Revenue and customers | Onboarding plan (kickoff, go-live, first value) | `portco.milestone_offsets` |
| Revenue and customers | Support export; transcript export | `portco.export_folders.<system>` |
| RFPs | Bid / no-bid policy | `portco.go_no_go` |

Every source read also gets its row in `meta.source_documents`, so Step 9 can
flag it when it changes. Fund-layer documents come from the fund's setup file
and are never asked here.
