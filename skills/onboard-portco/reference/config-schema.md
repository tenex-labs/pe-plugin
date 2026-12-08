# The config schema, the blank-field map and write-back

Loaded at Step 7. The card and the file are generated from the same values by
`scripts/setup_card.py`.

## Where the schema lives

The config's fields, types, layers and missing behaviors are defined once, in
[../../../shared/contracts/onboarding-config.md](../../../shared/contracts/onboarding-config.md).
This skill writes exactly that shape. It does not add fields, rename them or
fill one the contract does not have. The path is
`${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml`, per
[../../../shared/state-location.md](../../../shared/state-location.md).

Three rules from the contract that this skill is responsible for at write
time:

- **Every field is present, blank or not.** A blank is `null`, never a missing
  key and never a default.
- **`meta.blank_fields` lists every blank**, present even when empty.
- **`meta.source_documents` has one row per document read**, with
  `captured_at` and `modified_at_capture`, so Step 9 can compare.

## The blank-field map

The blank list is generated from this table. For each blank field, name every
skill it limits and how that skill degrades, from the contract's own "Used by"
and missing-behavior columns. In the reply each blank is named in plain words
(the field's name as a finance person would say it, an add-back by its name);
the Field column's path appears only in the support view, on request. The
Module column groups the list, and the Limits column is also where each
interview question's opening clause comes from (the Unlocks column in
[cfo-interview.md](cfo-interview.md)). Each blank is marked "skipped" (asked,
and deferred) or "not yet asked" (its module was not chosen). The card and
the save reply list only the blanks that limit a chosen module; the "not yet
asked" blanks of other modules stay in the list and fold into the one "Set up
more workflows" line (`setup_card.py wrapup`). The owner named
beside a blank is the role that would supply it (CFO, controller, legal, sales
or CS lead).

| Field | Module | Limits | How it degrades |
|---|---|---|---|
| `fund.board_pack_template` | Board and fund reporting | `board-pack-builder` | Asks for the template on first run |
| `fund.kpi_template` | Board and fund reporting | `board-pack-builder` (sponsor-reporting mode) | Asks for the template and definitions on first run |
| `fund.upload_format` | Board and fund reporting | `board-pack-builder` (sponsor-reporting mode) | Asks for the platform's format |
| `sector_defaults.*` | Board and fund reporting | `board-pack-builder` | No SaaS KPIs added; it says so |
| `portco.entities` | Company basics | `multi-entity-consolidator`, `close-manager` | Asked for on first run |
| `portco.entities[i].legal_name` | Company basics | `multi-entity-consolidator`, `board-pack-builder`, `covenant-lender-reporting` | "Not set"; downstream reporting is not ready until a named source (trial balance header, contract, registry document) gives it. Never filled from an ERP label |
| `portco.entities[i].ownership_pct` | Company basics | `multi-entity-consolidator` and the reporting it feeds | Blank, never 100%; downstream reporting is not ready. The platform entity still consolidates at 100% |
| `portco.reporting_currency`, `portco.platform_entity` | Company basics | `multi-entity-consolidator` | Asked for on first run |
| `portco.fiscal_calendar` | Company basics | `close-manager`, `variance-drivers`, all reporting | Asked for; no period-based figure until given |
| `portco.close_calendar` | Month-end close | `close-manager` | Asked for on first run |
| `portco.days_to_close_target` | Month-end close | `close-manager` | Older field, superseded by the close cadence's close target. Not listed as blank once the close target is set; otherwise days to close is reported without a target, and says so |
| `portco.credit_agreement` | Lender reporting | `covenant-lender-reporting` | Asked for on first run |
| `portco.add_backs` (or an item's `tag` / `amounts`) | Lender reporting, Board and fund reporting | `board-pack-builder`, `covenant-lender-reporting` | Untagged items applied by no consumer; missing amounts asked per period |
| `portco.company_definitions` | Board and fund reporting, Revenue and customers | `revenue-leakage-check`, `customer-health-check`, `deal-coach` | Asked for the part each uses |
| `portco.sales_methodology` | Revenue and customers | `deal-coach` | Asked for on first run |
| `portco.health` | Revenue and customers | `customer-health-check` | Asked for on first run |
| `portco.milestone_offsets` | Revenue and customers | `sales-to-cs-handoff-brief`, `customer-health-check` | Asked for on first run |
| `portco.collections_policy` | Collections | `ar-collections` | Promise holds and grace use their defaults; dispute review and step spacing are listed as gaps |
| `portco.credit_agreement` terms (EBITDA basis, cap base, debt basis, per-covenant formula, add-back eligibility) | Lender reporting | `covenant-lender-reporting` | The compliance certificate stays a held review draft and cannot be approved |
| `portco.policies.exception_materiality` (or the older `portco.materiality`), or one test's part (e.g. what the % is measured against) | Month-end close, Revenue and customers | `variance-drivers`, `board-pack-builder`, `revenue-leakage-check`, `close-manager`, `multi-entity-consolidator` | Asked for; nothing is flagged against an assumed threshold; a test missing a part is not applied as approved |
| `portco.policies.reconciliation_tolerance` | Month-end close | `close-manager` | Every non-zero reconciliation difference is "not checked: no confirmed reconciliation tolerance" |
| `portco.policies.intercompany_tolerance` | Month-end close (more than one entity) | `close-manager`, `multi-entity-consolidator` | Every intercompany difference above zero is "not checked: no confirmed intercompany tolerance"; never borrowed from another limit |
| `portco.policies.close_cadence` (or its close target or day count) | Month-end close | `close-manager`, `variance-drivers`, `board-pack-builder` | No close target or due day is applied; each run says so |
| `portco.dunning_cadence` | Collections | `ar-collections` | Asked for on first run |
| `portco.go_no_go` | RFPs | `rfp-responder` | Asked for on first run |
| `portco.systems.<role>` | Company basics | Every skill using that role | Asked which system the portco uses |
| `portco.export_folders.<system>` | The module of each skill reading that export | Every skill reading that export | Asked for the path; reads nothing until given |
| `portco.inbox_read` | Collections | `ar-collections` | Treated as off; reads the inbox export and says inbox-read is not set |

## Source readiness (Step 2)

For each system tested, `meta.source_readiness.<system>` records, per
[../../../shared/contracts/onboarding-config.md](../../../shared/contracts/onboarding-config.md):

| Dimension | Type | Passes when |
|---|---|---|
| `reachable` | boolean or `not checked` | The connector's tools exist in this session and return |
| `readable` | boolean or `not checked` | The record types this portco's skills need came back |
| `identity_confirmed` | boolean, `"partial: shared account"`, or `not checked` | The company is its own company or subsidiary in that system, and the name it returned was a row in a Systems section review the CFO confirmed (a name that differs from the company being set up is asked on its own). A system holding the company only as part of a shared account (a NetSuite Class in a shared or demo account) is `"partial: shared account"`, shown as "Partial: shared account", never `true` |
| `keys_present` | boolean or `not checked` | The fields the consuming skills join on came through |
| `coverage_window` | `{start, end}` dates, or `not checked` | A window is present **and** its `end` reaches the period or "as of" date the module needs; a window that does not reach far enough fails this dimension even though it is not `not checked` |
| `as_of` | timestamp with zone, or `not checked` | A timestamp is present **and** is no older than the module's freshness limit, where one is set; with no limit set, present is enough |
| `freshness_limit` | `null`, or a duration the company set | Stays `null` until the company sets one. Never a number the plugin picked. Not itself a pass/fail dimension — it is the limit `as_of` is checked against |

`reachable`, `readable`, `keys_present` are booleans (or `not checked`).
`identity_confirmed` adds the one named exception above. `coverage_window`
and `as_of` are typed values, not booleans: each **passes** only when its
value is present and adequate (the window reaches far enough, the date is
within any set freshness limit), and reads as `not checked` otherwise — a
dimension is never marked passing just because a date or window exists if it
does not cover what the module needs. **A source is ready for a module only
when every dimension that module needs passes**; otherwise the readiness
line names the dimension that does not and why (missing, or present but
insufficient). The word "verified" is never used for a source, in the reply
or the config.

## Write-back from other skills

A skill that finds a blank field it needs asks for it on first run and writes
it back. Every skill follows the same four rules when it does:

1. **Write only the value the user gave**, to that one field. Nothing else in
   the file changes. **If no config file exists yet** (a skill run before
   onboarding), first create it in the full contract shape: every field present
   and `null`, `meta.blank_fields` listing every field, `meta.source_documents:
   []`, `sector_defaults.status: draft_starter_set`. Then write the one value.
2. **Set `meta.written_by`** to the writing skill and `meta.written_at` to now.
3. **Remove the field from `meta.blank_fields`.**
4. **Emit the saved line** from
   [../../../shared/state-location.md](../../../shared/state-location.md).

An unattended run never writes back: nobody supplied a value. It lists the
field as a gap and completes everything else, per
[../../../shared/scheduling.md](../../../shared/scheduling.md).

A value that would need validation here (an entity, a calendar, a folder path)
is validated the same way when another skill writes it back.
