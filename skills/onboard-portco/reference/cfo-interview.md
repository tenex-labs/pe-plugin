# The CFO interview

Loaded at Steps 1a–4. Fund layer and sector defaults come first, then the
module choice, then only the groups the chosen modules need. The CFO is asked
only for portco-layer fields; anything the fund layer filled is shown for
reference, never asked.

**Who is answering.** The portco CFO, or a controller they hand a group to. Not
an IT admin. Ask in finance language, and accept "I'd have to ask" as a
complete answer: the field is `null` and goes on the blank list.

**Prefer a document to a recital.** Where a field lives in a document (the
onboarding workbook, the credit agreement, call guides, a close calendar
spreadsheet), read it first and put what it says to the CFO as a section
review, per [section-review.md](section-review.md). Ask only for what no
source answered. Where no source says where a document lives, the location
questions are in [data-location-questions.md](data-location-questions.md).
Every document read goes into `meta.source_documents` with its `captured_at`
and its modified date at capture, so the scheduled refresh can flag it later.

---

## Question format

1. **Use AskUserQuestion, with 2 to 4 options.** A section review is one
   question with Confirm all / Edit / Skip; up to four go in one call. The tool's free-text "Other"
   slot doubles as **Skip / "I'd have to ask"**. A skip records the field as
   `null` and adds it to `meta.blank_fields`. Never re-ask it in the same
   session.
2. **Free text only for names, paths, verbatim definitions and amounts.** An
   entity name, a folder path, the ARR definition as the portco writes it, a
   $ floor: these are typed, never picked.
3. **Never put a number the plugin chose in an option.** No typical
   materiality %, $ floor, health weight, cadence in days, go/no-go threshold
   or ownership %. Numbers are free text from the CFO, or blank. The option
   list may offer "I'll type it" and "Skip". The one exception is a value read
   from the company's own named source, shown with that source and its date
   (a conflict between two sources, the policy review): that is the
   company's number, not a suggestion.
4. **Values read from a source are confirmed by section** (Confirm all /
   Edit / Skip), per [section-review.md](section-review.md). One value per
   question (Yes / Correct it / Skip) only for a conflict, a failed check, a
   verbatim definition (a covenant, a stage's criteria) or a missing required
   input.
5. **The user sees what they are confirming.** The question box shows only
   the question and its options, not the rest of the reply, and the user
   may not scroll up. So:
   - Print the section's rows (or the policy, conflict or check) in the reply
     text **before** the AskUserQuestion call, in the same turn. Never ask
     about rows that are only in your notes, a file or a later message.
   - The question stands on its own: it names the section and its key values
     in plain words, e.g. "Calendars: 12 calendar-month periods (Jan–Dec),
     year end 31 Dec, close target BD8 (from the close calendar, 1 Oct 2026).
     Confirm these?" Never "does the Calendars section look right?", never
     "for every period-based figure", never a reference to something above.
   - Each option's description says what that choice saves or leaves blank
     ("Confirm all: saves these 3 calendar rows as confirmed by you, today").
   - A section too long for the question (more than about 3 values) is
     summarised in the question ("Entities: 3 entities: Example Co US 100%,
     Add-on Co 80%, Example Co CA 100%") and listed in full in the reply text.
6. **Fallback: plain questions.** Where AskUserQuestion is not available (an
   unattended run, or a host without the tool), ask the same question as plain
   text with the options written out. An unattended run asks nothing: every
   field it would ask is a gap, per
   [../../../shared/scheduling.md](../../../shared/scheduling.md).

**Open each question with what it unlocks.** One plain clause first, naming
the outputs the answer feeds, taken from the Unlocks column below (which comes
from the Limits column of [config-schema.md](config-schema.md)). For example:
*"For covenant tests and the compliance certificate: where does the current
credit agreement live?"* Never open with a config field name.

---

## After the modules are chosen

1. **Fund setup file, for a selected module that uses it.** Read any supplied
   file first. For Board and fund reporting, when its
   location remains unknown, ask: *"Has your fund sent you a pre-filled setup file for
   this plugin? If so, upload it or tell me where it is."* This is a request
   for a file, not an interview of fund-layer content. Load it, then show what
   it filled: board-pack template, KPI template and definitions, upload
   format, reporting rules. Close-only and
   collections-only setup proceed directly to company sources. When the
   user already said documents are unavailable, record the gap and continue.
2. **Sector defaults.** Load the defaults for the portco's sector from
   [../../../shared/sector-defaults.md](../../../shared/sector-defaults.md),
   marked `draft_starter_set`, copy its values into the
   config's `sector_defaults`, and say they are a draft. Show which typical KPIs, SaaS KPIs
   and QoE request list they bring.

If the fund's file is not supplied, say so once and move on. Do not ask the CFO
to fill fund-layer fields; they stay blank and listed.

---

## Choose the modules first (first setup)

Ask which modules to set up first, as two multi-select questions (the tool
allows at most 4 options per question):

- **Finance:** Month-end close · Lender reporting · Board and fund reporting · Collections
- **Commercial:** Revenue and customers · RFPs

**Company basics is always included** and is not an option: groups 1–3 below.
"Set up everything" (or a request for a full walk) asks every group in table
order. Free text "Skip" on both questions means Company basics only.

### Module-to-groups map

Read, test and ask only the groups, fields and systems of the chosen modules.
A field or system two modules share is handled once. **Only the five priority
connectors are ever tested live: NetSuite, Salesforce, Gong, Microsoft 365,
Google Drive**, and only the ones a chosen module actually needs — a system no
chosen module lists is not tested and not mentioned. The "Systems tested"
column below names only these. Every other source a module uses (Business
Central or Sage Intacct when the ERP isn't NetSuite, HubSpot, Ramp, Workday or
ADP, Avalara, Docusign, Clari + Salesloft, Gainsight, Planhat, Pendo, Intercom,
Zoom, Adobe InDesign, and any system named for the first time) is never
reachability-tested: it goes straight to the export-folder question in Group
10, per [priority-connectors.md](priority-connectors.md).

| Module | Skills it covers | Groups and fields asked | Systems tested (live) |
|---|---|---|---|
| Company basics (always) | every skill | 1 Systems (the roles the chosen modules use); 2 Entities; 3 `fiscal_calendar` | NetSuite, when it is an entity's ERP; Microsoft 365 or Google Drive, the files platform |
| Month-end close | `close-manager`, `multi-entity-consolidator`, `variance-drivers` | 3 `close_calendar`; 9 `policies` (the policy review, with the close target in business days); 10 `export_folders` for each export-read ERP | NetSuite, when it is an entity's ERP |
| Lender reporting | `covenant-lender-reporting` | 4 Credit agreement; 5 Add-backs (bank tag); 10 `export_folders` for payroll (Workday or ADP) | NetSuite, when it is an entity's ERP |
| Board and fund reporting | `board-pack-builder` (board pack and sponsor reporting) | 5 Add-backs (board tag); 6 Company definitions; 10 `export_folders` for headcount (Workday or ADP) | NetSuite, when it is an entity's ERP; Salesforce, when it is the CRM |
| Collections | `ar-collections` | 9 `dunning_cadence`; 10 `export_folders` for the AR tool and collections inbox, `inbox_read` | NetSuite, when it is an entity's ERP; Salesforce, when it is the CRM |
| Revenue and customers | `revenue-leakage-check`, `billing-setup-validator`, `customer-health-check`, `deal-coach`, `sales-to-cs-handoff-brief` | 6 Company definitions; 7 Sales; 8 Customer success; 9 `policies` (exception materiality); 10 `export_folders` for support and transcripts | Salesforce, when it is the CRM; NetSuite, when it is an entity's ERP; Gong, for call transcripts |
| RFPs | `rfp-responder` | 9 `go_no_go` | None of the five, unless another chosen module already tested one this run |

A context source (Snowflake, Databricks) is never tested live; where the
saved setup or the workbook names one, it is recorded as a file export the
same as any other non-priority source.

Group 11 (Cadence) is asked only for the recurring skills of the chosen
modules.

**A field no chosen module needs is not asked.** It is `null` and in
`meta.blank_fields`, marked "not yet asked" (as opposed to "skipped"), and
the reply folds it into the one "Set up more workflows" line instead of
listing it. It fills just in time: the skill that needs it asks on its first
run and writes it back, per the write-back rule in
[config-schema.md](config-schema.md).

On a reconfigure or refresh there is no module question: Step 8 or Step 9 of
the SKILL applies.

---

## Portco-layer groups

Each group names the config fields it fills, per
[../../../shared/contracts/onboarding-config.md](../../../shared/contracts/onboarding-config.md),
and what the answer unlocks. The table order is the order for a full walk.

| # | Group | Fields | Unlocks | Ask |
|---|---|---|---|---|
| 1 | Systems | `systems` (erp, crm, files, transcripts, cs_health, support, hris, tax, esign, spend, forecast, context, layout) | Which system every skill reads for each role | The Systems section review: each role the chosen modules use, with what the workbook says and what Step 2 found live. A role no source names is asked: *"Your ERP: NetSuite, Business Central, Sage Intacct by export, or something else?"* A role the portco does not have is `null` |
| 2 | Entities | `entities`, `reporting_currency`, `platform_entity` | The consolidation, FX translation and the close by entity | The Entities section review, from the workbook and the ERP's entity list. With no source: *"List each legal entity: name, currency, ERP, parent, and the ownership %."* (free text) Then the reporting currency and which entity is the platform. Validated against the ERP at Step 5 |
| 3 | Calendars | `fiscal_calendar`, `close_calendar` | Every period-based figure; close progress | The Calendars section review, from the fiscal calendar (12 or 13 periods) and the close calendar (task, owner, due day as a BD number). Where no source says, ask where they live and read them. The close target (BD number) and holidays are asked in the policy review with the close cadence |
| 4 | Credit agreement | `credit_agreement` | Covenant tests, headroom and the compliance certificate | Ask where the current credit agreement and amendments live, and read them. Take each covenant's definition verbatim, its test (maximum or minimum), threshold and test dates. Confirm each covenant on its own |
| 5 | Add-backs | `add_backs` | Adjusted EBITDA for the board pack, bank EBITDA, and the QoE pre-check | One item at a time: name, tag (board, bank or both), cap if the agreement has one, whether support is attached and where. Amounts per period only if the CFO has them; otherwise blank, and the skill that needs one asks for that period |
| 6 | Company definitions | `company_definitions` | ARR, segments and regions in the leakage check, health scores, deal coaching and the board pack | ARR as the portco defines it, verbatim (free text); regions; segments; product lines |
| 7 | Sales | `sales_methodology` | Call scoring, deal risk and the weekly rep rollup | Per team: methodology, then **criteria by stage as a map**: each CRM stage name and the list of criteria a deal must meet at that stage. Read the call guide first where there is one and propose the map from it; then confirm it **one stage at a time** (Yes / Correct it / Skip). A prose answer ("per call guide") is not a map: it stays `null` until each stage is confirmed. Then the stage past which no economic buyer is a risk |
| 8 | Customer success | `health`, `milestone_offsets` | Health scores, at-risk ARR and onboarding milestones | Per segment: usage benchmark, contact cadence target in days, thresholds, the four weights (all free text); then days from contract start to kickoff, go-live and first value |
| 9 | Policies and thresholds | `policies` (exception materiality, reconciliation tolerance, close cadence), `dunning_cadence`, `go_no_go` | Which variances, differences and leakage are flagged; when the close reports; the dunning schedule; the RFP bid decision | The three close policies in one policy review, per [policy-review.md](policy-review.md). The dunning steps and their days past due; RFP go/no-go weights, deal-size minimum and threshold: free text, or from the company's own document |
| 10 | Export folders and inbox | `export_folders`, `inbox_read` | Every skill that reads a system by export; reading the collections inbox directly | For every system in group 1 read by export: *"Where does that export land?"* Each path is checked at Step 5. No path yet is `null`, not a blocker: a skill that needs that system's data before a scheduled export exists still reads a file the user attaches or pastes that run, per [../../../shared/state-location.md](../../../shared/state-location.md) ("Where inputs come from"). Then: *"Has your IT approved direct reading of the collections inbox?"* (Yes / No / Skip). Off unless yes |
| 11 | Cadence | `cadence` | When each recurring skill is expected to run | Which schedule the portco wants for each recurring skill, per [../../../shared/scheduling.md](../../../shared/scheduling.md). Recording it schedules nothing |

**Never offer a number for the CFO to accept.** A common example dunning
cadence (1 / 15 / 30 / 60) is asked, not proposed. No typical materiality, no
typical health weights, no typical go/no-go threshold is named, even as a
prompt or an option.

---

## Context sources

Where Snowflake, Databricks or another connected system is live, it may be
read to support an answer the CFO gives, and the CFO confirms the value. It
never replaces the CFO's answer, and onboarding reads nothing else from it.

---

## Ending the interview

Stop when every chosen module's groups have an answer or a deferral (on a
full walk: every group). Then go to Step 5 (validation), Step 5a (the policy
review) and Step 7 (the setup card). Do not re-ask a deferred field in the same session; it is on the blank
list, and the skill that needs it asks on its first run.
