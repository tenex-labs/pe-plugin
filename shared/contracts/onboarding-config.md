# Contract: the onboarding config

**Emitted by** `onboard-portco`, and by any skill writing back a blank field
the user supplied (onboarding step 6)
**Consumed by** every skill; Step 1 of each reads it first
**Contract version** 1.7

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

The onboarding config is the foundation every other skill reads first. Four
things shape the file.

**Three layers, one file.** The configuration has three layers, and a lower
layer is the starting point the one above overrides:

| Layer | Owned by | Holds |
|---|---|---|
| `sector_defaults` (lowest) | The plugin | Typical KPIs and conventions per sector, e.g. SaaS ARR, NRR, GRR; the standard QoE request list |
| `fund` | The fund, via a pre-filled setup file | Sponsor templates and reporting rules, shared by every portco of that fund |
| `portco` (highest) | The portco CFO, via `onboard-portco` | Entities, fiscal calendar, credit agreement, sales methodology, export folder paths, and the rest of the table below |

The fund layer is loaded before the CFO is asked anything, and the CFO is asked
only for portco-layer fields. Keeping the layers as separate blocks means a
consumer can say which layer a value came from, and a refreshed fund setup file
replaces only its own block.

**Every field must survive "a skill runs before onboarding."** A skill finding
a blank field it needs asks for it on first run and writes it back. So every field below is allowed to be blank, and a blank is
always `null` with the field still present, never a missing key and never a
default. The config also lists its blank fields, so a consumer does not have to
discover them.

**Staleness needs a capture date per source document.** Staleness = source
modified date later than config capture date. Each document the config was
built from (the credit agreement, the fund setup file, the sponsor templates,
call guides) carries the date it was captured, so the scheduled refresh can
flag it.

**Approved policies are recorded once and reused.** Exception materiality
(one or more tests, v1.4), the reconciliation tolerance, the intercompany
tolerance (v1.4) and the close cadence live in one `policies` block (v1.3),
each with a plain worked example, who confirmed it, when, and from what
source. Skills read a policy from there and never ask for it again unless the
value or its source changed. A policy is applied only when it is complete;
an incomplete one is never shown as approved. See "Policies" below.

**Path:** `${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml`, one file, per
[../state-location.md](../state-location.md). It never holds a credential, per
[../secret-config.md](../secret-config.md).

---

## Fields

### `meta`

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.7"`. A `"1.6"`, `"1.5"`, `"1.4"`, `"1.3"` or `"1.2"` file is read as is: a pre-1.7 file's `sector_defaults.standard_qoe_request_list`, `fund.diligence_request_list`, `portco.exit` and an add-back's `support_attached`/`support_ref` are keys this schema no longer defines — not read, same as any key the schema does not have, never an error; earlier than 1.6, `source_readiness.*.capabilities` is absent and read as `not checked`; a 1.3 file's single `exception_materiality` mapping is read as a one-test list and it has no `intercompany_tolerance` (blank); a 1.2 file has no `policies` block, and the older fields are read as aliases (see "Policies") |
| `portco` | string | Required | Rule 8 |
| `written_at` | timestamp with zone | Required | Last write |
| `written_by` | string | Required | `onboard-portco`, or the skill that wrote a field back |
| `blank_fields` | list of field paths | Required | Present even when empty. Every field left blank, as the onboarding output requires, including the blanks of modules not set up yet (the setup card and the save reply list only those that limit a chosen module, and fold the rest into one "set up more workflows" line; this list keeps them all) |
| `source_documents` | list | Required | One row per document the config was built from: `name`, `path`, `location`, `layer`, `captured_at` (the config capture date), `modified_at_capture`. Present even when empty. `location` (v1.2) is where the CFO said the document lives: `{kind, ref}`, `kind` one of `files_folder` (a SharePoint, OneDrive or Drive folder), `data_room`, `upload` or `not held`, and `ref` the folder path or upload name. A document the CFO does not have is a row with `kind: not held` and `path` null, so the gap is visible |
| `field_confirmations` | map of field path → `{confirmed_by, confirmed_at, source}` | Degrades | v1.2. Who confirmed each value and from what (`source`: a document name, "CFO interview, <date>" or "supplied in chat, <date>"). A field with a value and no entry here is **unconfirmed**: a consumer that applies it as a threshold labels the result `policy_pending` and lists it in diagnostics. An entry in `portco.policies` carries its own `confirmed_by`, `confirmed_at` and `source`, which count the same as an entry here. Present even when empty |
| `source_readiness` | map of system → readiness record | Degrades | v1.2. One record per system in `systems` and `export_folders`. Each dimension is `true`, `false` or `not checked`: `reachable` (the tools or folder answer), `readable` (a record or file was actually read), `identity_confirmed` (`true` only when the company is its own company or subsidiary in that system and its name was shown to the CFO and confirmed; `"partial: shared account"` when the system holds the company only as part of a shared account, e.g. a NetSuite Class in a shared or demo account, never `true`; `false` when the name shown is not this company; `"not checked"`), `keys_present` (the join keys the modules need came through). Plus `coverage_window` (`{start, end}` of the data seen, or `not checked`), `as_of` (timestamp with zone of the read), and `freshness_limit` (null until the company sets one; never a number the plugin chose). v1.6: `capabilities` (map of capability name → `true`/`false`/`not checked`), present only for `salesforce` (`attachments_readable`) and `gong` (`raw_transcripts`) — a specific capability proven by a sampled read, never assumed from a connector's general reachability or a vendor's documented capabilities. A source is **ready for a module** only when every dimension that module needs is `true`. The word "verified" is never used for a source |

### `sector_defaults` — owned by the plugin

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `sector` | string or null | Degrades | E.g. `software`. Null means no sector defaults apply, and the consumer says so |
| `typical_kpis` | list or null | Degrades | Typical KPIs per sector |
| `saas_kpis` | list or null | Degrades | ARR, NRR, GRR for SaaS portcos. Absent for a non-SaaS portco, and then `board-pack-builder` does not add them |
| `status` | enum | Required | `draft_starter_set`: the sector defaults are a starter set, not a confirmed standard |

### `fund` — loaded from the fund's pre-filled setup file

| Field | Type | Behavior | Used by |
|---|---|---|---|
| `fund_name` | string or null | Degrades | All reporting |
| `setup_file` | `{path, captured_at}` or null | Degrades | Null means the fund layer was not supplied; every fund field below is then blank and asked for |
| `board_pack_template` | `{path, captured_at}` or null | Required for `board-pack-builder` | Sponsor board-pack template |
| `kpi_template` | `{path, captured_at, definitions}` or null | Required for `board-pack-builder` (sponsor-reporting mode) | The fund's KPI template and its KPI definitions |
| `upload_format` | string or null | Degrades | The fund platform's upload format, read from the fund layer |
| `reporting_rules` | text or null | Degrades | Fund reporting rules |

### `portco` — captured from the CFO interview

Each row is a field captured at setup, or a field a skill's inputs name as
"Onboarding config."

| Field | Type | Behavior | Used by |
|---|---|---|---|
| `entities` | list | Required for multi-entity-consolidator, close-manager | One row per entity: `entity_id`, `entity_id_verbatim` (the entity as the ERP names it), `legal_name`, `legal_name_source`, `name`, `currency`, `erp`, `parent`, `ownership_pct`. Plus `validated_against_erp` (`true`, `false` or `not checked`) and `validated_at`. **`legal_name`** (v1.4) is set only from a named source (a trial balance header, a contract, a registry document), recorded in `legal_name_source`; unknown is `null` ("not set"), never an ERP label, a short code or a placeholder. A row without the `legal_name` key (an earlier file) reads `entity_id_verbatim` as its legal name, with no source recorded. **`ownership_pct`** `null` means that entity's ownership is blank: never read as 100% |
| `reporting_currency` | string or null | Required for multi-entity-consolidator | The consolidator translates to the reporting currency. Asked if blank |
| `platform_entity` | string or null | Required for multi-entity-consolidator | The platform's chart of accounts is the one every entity maps to. Asked if blank |
| `fiscal_calendar` | `{period_count, periods: [{period_id, start, end}]}` | Required for close-manager, variance-drivers, all reporting | `period_count` must be 12 or 13, or the answer fails validation |
| `close_calendar` | list of `{task, owner, day_n_due}` | Required for close-manager | Day N after period end, counted in `policies.close_cadence.day_basis` (business days for new writes: `3` is BD3) |
| `days_to_close_target` | integer or null | Degrades (older field) | Superseded in v1.4 by `policies.close_cadence.target_day`. Read only when `target_day` is blank, as a **calendar-day** target (what it meant). A new write leaves it `null` and does not list it in `blank_fields` once `target_day` is set |
| `credit_agreement` | `{path, captured_at, ebitda_basis, ownership_adjustment, cap_base, debt_basis, covenants: [...]}` or null | Required for covenant-lender-reporting | Each covenant: `name`, `definition` (verbatim from the agreement), `test` (`maximum` or `minimum`), `threshold`, `test_dates`, and (v1.5) `numerator` and `denominator` (maps of input name to +1 or −1, captured from that definition) with `confirmed_by`. v1.5 agreement terms: `ebitda_basis` (the ownership basis the agreement's EBITDA is on), `ownership_adjustment`, `cap_base` (`before_addbacks` or `after_addbacks_before_cap`, for a % cap), `debt_basis` (`total` or `net`). Any of these blank, or an add-back's `addback_eligible` blank for a `bank` or `both` item, holds the compliance certificate as a review draft: it cannot be approved until resolved |
| `add_backs` | list | Required for board-pack-builder, covenant-lender-reporting | The one shared add-back list. See below |
| `company_definitions` | `{arr_definition, regions, segments, product_lines}` | Required for revenue-leakage-check, customer-health-check, deal-coach (the parts each uses) | ARR as the portco defines it |
| `sales_methodology` | list, one per team | Required for deal-coach | `team`, `methodology` (e.g. MEDDICC), `criteria_by_stage`, `call_guides` (`{path, captured_at}`), `economic_buyer_stage`. `criteria_by_stage` (typed in v1.2) is a **map of CRM stage name, verbatim, to a list of criterion ids** of the methodology (e.g. `"Stage 2 - Discovery": [metrics, identify_pain, champion]`), confirmed by the owner. A prose value ("per call guide") is not a map and counts as blank. `economic_buyer_stage` is the CRM stage by which the economic buyer should be engaged |
| `health` | list, one per segment | Required for customer-health-check | `segment`, `usage_benchmark`, `contact_cadence_target_days`, `thresholds`, `weights` (`usage_ratio`, `contact_gap`, `open_tickets`, `sentiment`). How each input is scaled before weighting is not set in the config; customer-health-check asks for it at run time |
| `milestone_offsets` | list, one per segment | Required for sales-to-cs-handoff-brief, customer-health-check | `segment`, and days from contract start for `kickoff`, `go_live`, `first_value` |
| `policies` | `{exception_materiality, reconciliation_tolerance, intercompany_tolerance, close_cadence}` | Required (or its alias `materiality`) for variance-drivers, board-pack-builder, revenue-leakage-check, close-manager, multi-entity-consolidator (the parts each uses) | v1.3; `exception_materiality` as a list of tests and `intercompany_tolerance` are v1.4. The approved company policies, each with a worked example and its confirmation. See "Policies" below. Supersedes `materiality` |
| `materiality` | `{variance_pct, dollar_floor, currency, recon_tolerance}` | Degrades (alias) | The v1.2 fields, kept so older files still work. Read only where `policies` does not hold the entry: `variance_pct`, `dollar_floor` and `currency` as `policies.exception_materiality`; `recon_tolerance` (`{amount, currency, confirmed_by, confirmed_at}` or null) as `policies.reconciliation_tolerance`. A new write goes to `policies`, never here. One pair serves every skill that reads it |
| `collections_policy` | `{promise_hold, promise_grace_days, dispute_owner, dispute_review_days, min_days_between_steps, exception_owner}` or null | Degrades for ar-collections | v1.5. `promise_hold` (default true) holds dunning while a promise to pay is active; `promise_grace_days` (default 0) before a promise counts as broken; `dispute_owner` and `exception_owner` default to the account owner; `dispute_review_days` and `min_days_between_steps` blank are listed as gaps, never defaulted |
| `dunning_cadence` | list of `{step, day_past_due}` | Required for ar-collections | An example is reminder at 1, firm at 15, escalation at 30, final at 60. It is never filled from the example: the cadence is asked for |
| `go_no_go` | `{weights, deal_size_minimum, threshold}` | Required for rfp-responder | Weights for product fit, deal size vs. minimum, incumbent risk, requirement coverage, time to deadline |
| `systems` | map of role → system | Required for every skill (the roles it uses) | Which connector or export each role uses. See below |
| `export_folders` | map of system → `{path, exists, checked_at}` | Required for each skill reading that export | An absolute path, or a path relative to the folder the user works in (the connected folder in Cowork, the working directory in Claude Code); never a path inside the plugin's own folder. A path that does not exist fails validation. The contract storage export (signed contracts, read by every skill that reads the signed contract) is keyed `contracts` |
| `inbox_read` | boolean | Required for ar-collections | `false` unless the portco's IT allows direct inbox reading. Off means the collections inbox export is read |
| `cadence` | map of skill → schedule text | Optional | The schedule set at onboarding, recorded for reference. Recording it does not schedule anything, per [../scheduling.md](../scheduling.md) |

### The add-back list

One list, shared. Each item:

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `name` | string | Required | |
| `addback_eligible` | boolean or null | Degrades | v1.5. Whether the credit agreement allows this item in bank EBITDA. Blank on a `bank` or `both` item holds the certificate as a review draft |
| `tag` | enum or null | Degrades | `board`, `bank` or `both`. An untagged item is applied by no consumer, and each consumer names it |
| `cap` | `{basis, value}` or null | Degrades | The credit agreement's cap where there is one, e.g. `{basis: pct_of_ebitda, value: 0.10}`. Null means no cap |
| `amounts` | list of `{period_id, amount, currency}` or null | Degrades | Amounts per period are supplied by the company. Null means the consumer asks for the period's amount |

### Policies

`portco.policies` (v1.3; v1.4 adds the list of materiality tests, the
intercompany tolerance and the business-day close calendar) holds the
company's approved close and reporting policies. Each entry is the value, a
plain worked example, and who confirmed it, when and from what:

```yaml
policies:
  exception_materiality:          # v1.4: a LIST of tests. A v1.3 single mapping is read as a one-test list.
    - {name, period, dimension, pct, pct_base, amount, currency, combine, example, confirmed_by, confirmed_at, source}
  reconciliation_tolerance: {amount, currency, example, confirmed_by, confirmed_at, source}
  intercompany_tolerance:   {amount, currency, example, confirmed_by, confirmed_at, source}   # v1.4
  close_cadence: {status_runs, variance_day, reporting_day, day_basis, target_day, holidays, example, confirmed_by, confirmed_at, source}
```

| Entry | Field | Type | Notes |
|---|---|---|---|
| `exception_materiality[]` | `name` | text or null | The test's name as the company says it ("Monthly entity test"). Blank: named from its period and dimension |
| | `period` | `monthly`, `quarterly`, or null | Which reporting period the test is set for. Missing is read as `monthly` |
| | `dimension` | `consolidated`, `entity`, `site`, or null | What the test is applied to: the group, each entity, or each site. Missing is read as `consolidated` (the v1.3 meaning) |
| | `pct` | decimal or null | The % test, as a fraction (`0.05` is 5%) |
| | `pct_base` | `gl_balance`, `compare_balance` or null | What the % test is a percentage of. **Required whenever the test uses the %** (`combine` `both`, `either` or `pct_only`); asked at setup as part of keeping the % test, with a worked example for each base; the only other answer is dropping the % test (then `combine` becomes `amount_only`). Null: the test is not complete, and a % test never clears a non-zero difference |
| | `amount` | number or null | The amount test, in `currency` |
| | `currency` | ISO code or null | Required whenever the test uses the amount |
| | `combine` | `both`, `either`, `pct_only`, `amount_only`, or null | How the two tests combine. `both`: an item is flagged only when it is over both tests. `either`: flagged when over either. `pct_only` / `amount_only`: one test alone. Null means not set, and the test is not complete; it is never assumed |
| `reconciliation_tolerance` | `amount`, `currency` | number and ISO code, or null | The confirmed tolerance for a reconciliation difference, separate from materiality. Null by default |
| `intercompany_tolerance` | `amount`, `currency` | number and ISO code, or null | v1.4. The confirmed limit for the difference between the two sides of an intercompany pair. Null by default. **Never borrowed** from the reconciliation tolerance, materiality or any other number |
| `close_cadence` | `status_runs` | `daily`, `weekly`, or text, or null | How often the close status runs during close |
| | `day_basis` | `business`, `calendar`, or null | v1.4. How every close day is counted. `business` (the default for new writes): Monday to Friday, minus the supplied holidays only; BD1 is the first business day after period end. `calendar`: what an earlier file's `days_to_close_target` meant |
| | `target_day` | integer or null | v1.4. The close target, in `day_basis` units (`8` with `business` is BD8) |
| | `variance_day` | integer or null | The day variance commentary is due, in `day_basis` units |
| | `reporting_day` | integer or null | The day the reporting package is due, in `day_basis` units |
| | `holidays` | list of dates, or null | v1.4. Optional. Only these dates are skipped as holidays; none are assumed |
| every entry and test | `example` | text | A plain sentence a finance person can check, e.g. "A USD 30,000 / 4% difference is flagged only if both tests are exceeded: not flagged." Written at setup from the values; never used in a calculation |
| | `confirmed_by`, `confirmed_at`, `source` | text, timestamp with zone, text | Who confirmed the policy, as a role with the company ("CFO, Example Co"; never a person's name or email address), when, and from what (a document name with its date, "CFO interview, <date>" or "supplied in chat, <date>"). With `confirmed_by` or `confirmed_at` blank, the policy is **unconfirmed**: a result built on it is labelled `policy_pending` |

**A complete policy** (scripts call `pc.policy_complete(entry)` in
[../scripts/pe_common.py](../scripts/pe_common.py), which returns the missing
parts in plain words):

- an exception-materiality test is complete only when `combine` is set, every
  test `combine` uses is set (the % test with its `pct_base`, the amount test
  with its `currency`), and `confirmed_by` and `confirmed_at` are set;
- a tolerance (reconciliation or intercompany) is complete with `amount`,
  `currency` and its confirmation;
- the close cadence is complete with `day_basis`, `target_day` and its
  confirmation.

**An incomplete policy is never shown as approved.** On the setup card it is a
remaining decision naming the missing part in plain words ("what the % is
measured against: the GL balance or the comparison balance?"); for a missing
% base the decision offers the base or dropping the % test, never a skip that
leaves the % test half set.

**How skills use it.**

- **Read once, never re-asked.** A skill reads the policy it needs from here
  (scripts call `pc.policy(config, name)`, `pc.materiality_tests(config,
  period, dimension)` and `pc.close_day_basis(config)` in
  [../scripts/pe_common.py](../scripts/pe_common.py)) and names it in plain
  words with who confirmed it and when. It asks again only when the value is
  blank, or when the value or its `source` changed since it was confirmed (a
  newer version of the source document, or a different value supplied in
  chat).
- **Each matching materiality test applies, with its own `combine`.** With
  a v1.4 list, a skill applies every test whose `period` matches the run
  (variance-drivers: `--period-type monthly` or `quarterly`) and whose
  `dimension` matches the line (or is `consolidated`); each test uses its own
  `combine` rule, and the skill names the test that flagged a line, per
  variance-drivers and board-pack-builder. A v1.3 single test keeps today's
  behaviour (variance-drivers: flagged only when both the % and the amount
  test are exceeded).
- **`combine` replaces the "how do the two tests combine" question** for a
  skill that asks it (close-manager's materiality test: `both` is both tests,
  `amount_only` the amount floor, `pct_only` the % test). A value the skill's
  script cannot apply is asked as before.
- **Business days, labelled.** Close days are counted in `day_basis` units
  and every count says its unit ("BD11 vs target BD8, 3 business days
  late"; an earlier file: "calendar days").
- **Backward-compatible alias.** A file without `policies` (a v1.2 file), or
  with an entry that is blank, is read through the older fields:
  `portco.materiality` `{variance_pct, dollar_floor, currency}` as one
  `exception_materiality` test (`pct`, `amount`, `currency`; `combine`,
  `pct_base` and `period` are then not set, so the test is not complete),
  with its confirmation in `meta.field_confirmations["portco.materiality"]`;
  and `portco.materiality.recon_tolerance` as `reconciliation_tolerance`.
  `portco.days_to_close_target` is read as `close_cadence.target_day` with
  `day_basis: calendar` when `target_day` is blank. `close_cadence` and
  `intercompany_tolerance` have no other alias. Writes go to `policies` only.
- **Blank tolerance.** With no reconciliation tolerance (blank in both
  places), any non-zero reconciliation difference is "not checked: no
  confirmed reconciliation tolerance", and no difference is reconciled on the
  materiality floor.
- **Blank intercompany tolerance.** Any intercompany difference above zero is
  "not checked: no confirmed intercompany tolerance". It is never read from
  the reconciliation tolerance, materiality or any other number.
- **Two sources, two limits.** When two sources state different values for one
  policy (the close checklist says USD 10,000, the policy memo USD 2,500),
  setup shows both with their sources and dates and asks which applies.
  Nothing applies the looser one silently.
- **Recording the schedule is not scheduling.** `close_cadence` records the
  approved rhythm; it schedules nothing, per [../scheduling.md](../scheduling.md).

### `systems` — which connector each role uses

| Role | Allowed values |
|---|---|
| `erp` (per entity in `entities`; one here as the portco default) | `netsuite`, `business_central`, `sage_intacct_export`, other ERP via export |
| `crm` | `salesforce`, `hubspot` |
| `files` | `microsoft_365`, `google_drive` (a config written before this name settled may still hold `google_workspace`; read it as `google_drive`, the same system, and do not rewrite it on a read-only run) |
| `transcripts` | `zoom_export`, `pasted`, `gong` (when its transcript capability is proven; see [../connector-setup.md](../connector-setup.md) "Capability proof") |
| `cs_health` | `gainsight`, `planhat`, `pendo`, `intercom`, `usage_and_support_exports` |
| `support` | `zendesk_export`, other via export |
| `hris` | `workday_export`, `adp_export` |
| `tax` | `avalara` |
| `esign` | `docusign` |
| `spend` | `ramp` |
| `forecast` | `clari_salesloft` |
| `context` | `snowflake`, `databricks` |
| `layout` | `indesign_export` (a template file the portco provides), `none` |

Each role is null when the portco has none. Setup for each system is in
[../connector-setup.md](../connector-setup.md).

---

## Worked example

A three-entity software portco, fund layer loaded, a few fields still blank:

```yaml
contract: onboarding-config
contract_version: "1.4"

meta:
  portco: "Example Co"
  written_at: 2026-09-29T16:40:00-06:00
  written_by: onboard-portco
  blank_fields: ["portco.add_backs[3].amounts", "portco.policies.reconciliation_tolerance", "portco.policies.intercompany_tolerance", "portco.entities[1].legal_name"]
  source_documents:
    - {name: "Fund setup file", path: "Finance/Config/fund-setup.xlsx", location: {kind: files_folder, ref: "Finance/Config/"}, layer: fund, captured_at: 2026-09-29, modified_at_capture: 2026-09-12}
    - {name: "Credit agreement (amended)", path: "Finance/Legal/credit-agreement-a2.pdf", location: {kind: files_folder, ref: "Finance/Legal/"}, layer: portco, captured_at: 2026-09-29, modified_at_capture: 2026-06-30}
    - {name: "AE call guide", path: "Sales/Enablement/ae-call-guide.docx", location: {kind: files_folder, ref: "Sales/Enablement/"}, layer: portco, captured_at: 2026-09-29, modified_at_capture: 2026-08-04}
  field_confirmations:
    "portco.sales_methodology[0].criteria_by_stage": {confirmed_by: "VP Sales", confirmed_at: 2026-09-29T15:40:00-06:00, source: "AE call guide"}
  source_readiness:
    netsuite: {reachable: true, readable: true, identity_confirmed: true, keys_present: true, coverage_window: {start: 2025-01-01, end: 2026-09-28}, as_of: 2026-09-29T14:02:00-06:00, freshness_limit: null}
    business_central: {reachable: true, readable: true, identity_confirmed: "partial: shared account", keys_present: true, coverage_window: {start: 2026-01-01, end: 2026-09-28}, as_of: 2026-09-29T14:04:00-06:00, freshness_limit: null}
    sage_intacct: {reachable: true, readable: true, identity_confirmed: "not checked", keys_present: true, coverage_window: {start: 2026-01-01, end: 2026-08-31}, as_of: 2026-09-29T14:05:00-06:00, freshness_limit: null}
    salesforce: {reachable: true, readable: true, identity_confirmed: false, keys_present: "not checked", coverage_window: "not checked", as_of: 2026-09-29T14:07:00-06:00, freshness_limit: null}

sector_defaults:
  sector: software
  typical_kpis: ["revenue growth %", "gross margin %", "EBITDA margin %", "cash conversion"]
  saas_kpis: [ARR, NRR, GRR]
  status: draft_starter_set

fund:
  fund_name: "Example Fund II"
  setup_file: {path: "Finance/Config/fund-setup.xlsx", captured_at: 2026-09-29}
  board_pack_template: {path: "Finance/Config/fund-board-pack.pptx", captured_at: 2026-09-29}
  kpi_template: {path: "Finance/Config/fund-kpi-template.xlsx", captured_at: 2026-09-29, definitions: "tab 'Definitions'"}
  upload_format: "Fund portal CSV, one row per KPI"
  reporting_rules: "Monthly KPI upload by business day 15; quarterly board pack."

portco:
  entities:
    - {entity_id: EX-US, entity_id_verbatim: "Example Co Inc.", legal_name: "Example Co Inc.", legal_name_source: "Trial balance header, Aug 2026", name: "Example Co US", currency: USD, erp: netsuite, parent: null, ownership_pct: 1.00, validated_against_erp: true, validated_at: 2026-09-29}
    - {entity_id: EX-UK, entity_id_verbatim: "Example Co UK", legal_name: null, legal_name_source: null, name: "Example Co UK", currency: GBP, erp: sage_intacct_export, parent: EX-US, ownership_pct: 1.00, validated_against_erp: "not checked", validated_at: null}
    - {entity_id: AO-CA, entity_id_verbatim: "Add-on Co Corp.", legal_name: "Add-on Co Corp.", legal_name_source: "Share purchase agreement, 2025-11-03", name: "Add-on Co (add-on)", currency: CAD, erp: business_central, parent: EX-US, ownership_pct: 0.80, validated_against_erp: true, validated_at: 2026-09-29}
  reporting_currency: USD
  platform_entity: EX-US
  fiscal_calendar:
    period_count: 12
    periods: [{period_id: FY26-P08, start: 2026-08-01, end: 2026-08-31}]   # 12 rows in the real file
  close_calendar:
    - {task: "Bank reconciliations", owner: "Senior accountant", day_n_due: 3}           # BD3
    - {task: "Deferred revenue roll-forward", owner: "Controller", day_n_due: 4}    # BD4
    - {task: "Intercompany confirmations", owner: "Senior accountant", day_n_due: 5}     # BD5
  days_to_close_target: null      # superseded by policies.close_cadence.target_day
  credit_agreement:
    path: "Finance/Legal/credit-agreement-a2.pdf"
    captured_at: 2026-09-29
    covenants:
      - {name: "Total net leverage", definition: "(total debt − unrestricted cash) ÷ LTM bank EBITDA", test: maximum, threshold: 5.00, test_dates: [2026-09-30, 2026-12-31]}
      - {name: "FCCR", definition: "(LTM bank EBITDA − unfinanced capex − cash taxes − restricted payments) ÷ (cash interest + scheduled principal)", test: minimum, threshold: 1.25, test_dates: [2026-09-30, 2026-12-31]}
  add_backs:
    - {name: "Transaction costs, Add-on Co acquisition", tag: both, cap: null, amounts: [{period_id: FY26-P08, amount: 260000, currency: USD}]}
    - {name: "Sponsor monitoring fee", tag: board, cap: null, amounts: [{period_id: FY26-P08, amount: 75000, currency: USD}]}
    - {name: "Restructuring severance", tag: both, cap: {basis: pct_of_ebitda, value: 0.10}, amounts: [{period_id: FY26-P08, amount: 140000, currency: USD}]}
    - {name: "Run-rate synergies, Add-on Co", tag: board, cap: null, amounts: null}
  company_definitions:
    arr_definition: "Annualized contracted recurring subscription fees, excluding services and usage overage"
    regions: [North America, UK]
    segments: [Enterprise, Mid-market, SMB]
    product_lines: [Core Platform, Analytics]
  sales_methodology:
    - team: "AE - Mid-market"
      methodology: MEDDICC
      criteria_by_stage:
        "Stage 2 - Discovery": [metrics, identify_pain, champion]
        "Stage 3 - Solution": [economic_buyer, decision_criteria]
        "Stage 4 - Negotiation": [decision_process, paper_process]
      call_guides: {path: "Sales/Enablement/ae-call-guide.docx", captured_at: 2026-09-29}
      economic_buyer_stage: "Stage 3 - Solution"
  health:
    - {segment: Mid-market, usage_benchmark: 0.70, contact_cadence_target_days: 30, thresholds: {red_below: 50, green_above: 70}, weights: {usage_ratio: 0.40, contact_gap: 0.20, open_tickets: 0.20, sentiment: 0.20}}
  milestone_offsets:
    - {segment: Mid-market, kickoff: 7, go_live: 45, first_value: 90}
  policies:
    exception_materiality:
      - {name: "Monthly entity test", period: monthly, dimension: entity, pct: 0.05, pct_base: gl_balance, amount: 50000, currency: USD, combine: both, example: "A USD 60,000 / 4% variance is not flagged: it is over the amount test but not the % test.", confirmed_by: "CFO", confirmed_at: 2026-09-29T15:10:00-06:00, source: "CFO interview, 2026-09-29"}
      - {name: "Quarterly consolidated test", period: quarterly, dimension: consolidated, pct: null, pct_base: null, amount: 150000, currency: USD, combine: amount_only, example: "A USD 160,000 quarterly variance is flagged; USD 140,000 is not.", confirmed_by: "CFO", confirmed_at: 2026-09-29T15:11:00-06:00, source: "Close policy memo, 2026-09-12"}
    reconciliation_tolerance: {amount: null, currency: null, example: null, confirmed_by: null, confirmed_at: null, source: null}
    intercompany_tolerance: {amount: null, currency: null, example: null, confirmed_by: null, confirmed_at: null, source: null}
    close_cadence: {status_runs: daily, variance_day: 10, reporting_day: 15, day_basis: business, target_day: 8, holidays: [2026-11-26], example: "Close status runs every business day of close; close by BD8; variance commentary by BD10; the reporting package by BD15.", confirmed_by: "CFO", confirmed_at: 2026-09-29T15:12:00-06:00, source: "Close calendar FY26, 2026-09-12"}
  dunning_cadence:
    - {step: reminder, day_past_due: 1}
    - {step: firm, day_past_due: 15}
    - {step: escalation, day_past_due: 30}
    - {step: final, day_past_due: 60}
  go_no_go:
    weights: {product_fit: 0.30, deal_size_vs_minimum: 0.15, incumbent_risk: 0.15, requirement_coverage: 0.30, time_to_deadline: 0.10}
    deal_size_minimum: {amount: 40000, currency: USD}
    threshold: 0.65
  systems:
    erp: netsuite
    crm: salesforce
    files: microsoft_365
    transcripts: zoom_export
    cs_health: planhat
    support: zendesk_export
    hris: adp_export
    tax: avalara
    esign: docusign
    spend: ramp
    forecast: clari_salesloft
    context: null
    layout: none
  export_folders:
    sage_intacct: {path: "Finance/Exports/Intacct/", exists: true, checked_at: 2026-09-29}
    zendesk: {path: "CS/Exports/Zendesk/", exists: true, checked_at: 2026-09-29}
    adp: {path: "HR/Exports/ADP/", exists: true, checked_at: 2026-09-29}
    ar_tool: {path: "Finance/Exports/AR/", exists: true, checked_at: 2026-09-29}
    collections_inbox: {path: "Finance/Exports/CollectionsInbox/", exists: true, checked_at: 2026-09-29}
    zoom: {path: "Sales/Exports/Zoom/", exists: true, checked_at: 2026-09-29}
    contracts: {path: "Finance/Exports/Contracts/", exists: true, checked_at: 2026-09-29}
    data_room: {path: "Finance/DataRoom/", exists: true, checked_at: 2026-09-29}
  inbox_read: false
  cadence:
    ar-collections: "daily, 7:00 MT"
    close-manager: "daily during close, days 1-10"
    variance-drivers: "monthly, day 10"
```

Note what the example shows. `EX-UK` is on Sage Intacct, which has no
connector, so it could not be validated against the ERP: it says
`not checked`, not `true`. Its ERP shows only "Example Co UK", and no document
setup read names its legal entity, so `legal_name` is `null` ("not set"), not
the ERP label: downstream reporting is not ready until a trial balance header
or contract gives it. Salesforce answered, but the org it showed was not
the one the CFO confirmed, so `identity_confirmed` is `false` and Salesforce
is not ready for any module, however many records it returned. Business
Central holds Add-on Co only as part of a shared account, so it is
`"partial: shared account"`, never `true`. No source has a freshness limit
yet. Materiality has two tests, each approved with its example: a monthly
test per entity (both tests must be exceeded; the % is of the GL balance) and
a quarterly consolidated amount test. The reconciliation and intercompany
tolerances are blank, so close-manager leaves every non-zero reconciliation
difference and every intercompany difference above zero not checked; neither
borrows the other's number. The close target is BD8 in business days, with
one holiday supplied; `days_to_close_target` is superseded and not in
`blank_fields`. The run-rate synergies add-back has no amounts:
`board-pack-builder` asks for the amount.

---

## Missing behavior for the consumer

| Situation | What the consumer does |
|---|---|
| The config file does not exist | The skill runs before onboarding. It asks for each field it needs on first run and writes each one back, per onboarding step 6. Before the first write-back it creates the file in this contract's full shape: every field present and `null`, `meta.blank_fields` listing every field, `meta.source_documents: []`, `sector_defaults.status: draft_starter_set`. Then it writes the one value. It names `onboard-portco` as the way to capture the rest |
| A field the skill needs is `null` | Required: the skill blocks the part that needs it, names the setting in plain words (never by path), asks for it, and writes the answer back. It never defaults. An unattended run lists it as a gap and completes the rest |
| A field is in `blank_fields` but the skill does not use it | Optional: no comment |
| A source document's modified date is later than its `captured_at` | Degrades: the skill uses the captured values and says at the top that the document is stale and was modified on that date |
| `entities[].validated_against_erp` is `false` | Required for consolidation: the entity list does not match the ERP, and the consolidator says which entities differ |
| `entities[].validated_against_erp` is `not checked` | Degrades: proceed, and say that entity was not checked against its ERP |
| `entities[].legal_name` null (or set with no `legal_name_source`) | Degrades: the legal name is "not set"; the skill never prints an ERP label, short code or placeholder as the legal name. Setup readiness: downstream reporting is not ready |
| `entities[].ownership_pct` null | Degrades: that entity's ownership is blank, never 100%. The platform entity still consolidates at 100%; only results that need the minority share are withheld. Setup readiness: downstream reporting is not ready |
| `fiscal_calendar.period_count` is not 12 or 13 | Required: the calendar failed validation; no period-based skill uses it |
| `export_folders[x].exists` is `false` | Required for the skill reading that export: the path failed validation |
| An add-back item has no `tag` | Degrades: the item is applied by no consumer and is named as untagged |
| An add-back item's `amounts` is null for the period | Degrades: the consumer asks for the amount; an unattended run excludes the item and names it |
| `sector_defaults.saas_kpis` absent | Degrades for `board-pack-builder`: ARR, NRR and GRR are not added, and the pack says the portco is not configured as SaaS |
| `fund.setup_file` is null | Degrades: every fund-layer field is blank and asked for; the consumer says the fund's setup file was not supplied |
| `systems.<role>` names a system whose tools are not live | Degrades: read that system's export folder if there is one, and say so with its "as of" date |
| `inbox_read` absent | Degrades for `ar-collections`: treated as off; the export is read, and the run says inbox-read is not set |
| A key in the file that this contract does not define | Not read. The skill names each such setting in plain words as "not read" (onboarding validation, or each skill's Step 1), with its key only in the support view, and never applies it. A fixed value a skill defines that the config leaves out (e.g. the 30-day milestone stall) stays the skill's fixed value |
| A value used as a threshold has no `meta.field_confirmations` entry | Degrades: compute the result, label it `policy_pending`, and name the unconfirmed setting in plain words (its field path only in the support view) |
| `policies.reconciliation_tolerance` blank (and `materiality.recon_tolerance` null) | Degrades for `close-manager`: any non-zero reconciliation difference is "not checked: no confirmed reconciliation tolerance"; a zero difference is still reconciled |
| `policies` absent (a v1.2 file) | Degrades: read `portco.materiality` and `portco.materiality.recon_tolerance` as aliases, per "Policies"; never an error |
| A policy's value or `source` changed since its `confirmed_at` | Degrades: the policy is unconfirmed until a person confirms the new value; results built on it are `policy_pending`, and an attended run asks once |
| `policies.exception_materiality.combine` null | Degrades: a skill that needs it asks how the two tests combine (an unattended run lists it as a gap). variance-drivers: a v1.3 single test keeps its both-tests rule; a test in a v1.4 list without `combine` is not complete and gives `policy_pending` flags |
| `policies.exception_materiality` is a v1.3 single mapping | Degrades: read as a one-test list (period monthly and dimension consolidated when missing); never an error |
| A materiality test uses the % and `pct_base` is null | Degrades: the test is not complete; it is not shown as approved, and a % test never clears a non-zero difference. Setup asks what the % is measured against |
| A policy is not complete (`pc.policy_complete` is false) | Degrades: never shown as approved; setup lists it as a remaining decision naming the missing part, and a result built on it is `policy_pending` |
| `policies.intercompany_tolerance` blank (or absent: a v1.3 file) | Degrades for `close-manager` and `multi-entity-consolidator`: any intercompany difference above zero is "not checked: no confirmed intercompany tolerance"; a zero difference still agrees. Never borrowed from the reconciliation tolerance or materiality |
| Two sources state different values for one policy | Setup shows both values with their sources and dates and asks which applies; nothing applies the looser one silently |
| `policies.close_cadence.day_basis` null with `target_day` set | Degrades: read as business days (the default for new writes) |
| `policies.close_cadence.target_day` null and `days_to_close_target` set (an earlier file) | Degrades: the old value is the close target in **calendar days**, and every count is labelled "calendar days" |
| `meta.source_readiness.<system>.identity_confirmed` is `"partial: shared account"` | Degrades: the source is not ready for a module that needs the company's identity; the run says the system holds the company only as part of a shared account, and reads that part only |
| `policies.close_cadence` blank | Optional: no comment; scheduling is unchanged |
| `sales_methodology[].criteria_by_stage` is not a map of stage → criterion ids | Required for `deal-coach`: treated as blank and asked for; an unattended run lists it as a gap. Scores from an inferred mapping go to diagnostics only |
| A `source_readiness` dimension a module needs is not `true` | Degrades: that source is not ready for the module, and the run says which dimension and why |
| `source_readiness.<system>.freshness_limit` null | Degrades: no freshness limit is applied; the run states each source's as of date and says no limit is set |
| `source_readiness.salesforce.capabilities.attachments_readable` or `source_readiness.gong.capabilities.raw_transcripts` is `not checked` or absent (a pre-v1.6 file) | Degrades: never treated as `true`; the skill that would read an attachment or a raw transcript reads the file-export alternative instead and says so |

## What is deliberately not here

- **Credentials.** Connector auth belongs to the host's connector settings.
- **Revolver availability, exchange rates, the revenue schedule and the other
  run-time inputs.** They are asked at run time and cited in each run's
  figures block. They are not config.
- **Tracker state.** Each skill's tracker is its own file, per
  [../state-location.md](../state-location.md).
