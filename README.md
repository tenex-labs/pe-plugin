# PE Plugin

**By Tenex**

Skills for the finance, sales and CS work at a private-equity-backed portfolio
company. The multi-entity close, variance commentary, the board pack and the
fund's KPI requests, covenant and lender reporting, revenue leakage, AR
collections, customer health, deal coaching and RFPs. Underneath all of it is
one config file that holds the portco's entities, calendars, credit agreement,
add-backs and definitions, so no skill hard-codes any of them.

You do not need to memorize anything. Describe what you need and the right
skill picks it up. **Every output is a draft a person sends.** No skill sends an
email, uploads to the fund's platform, signs a certificate or writes to the ERP
or CRM.

Works in Cowork and in chat. Cowork with a folder connected is the smoother
setup for the recurring skills, because files are read and saved for you.

**Your setup can follow you without a folder.** At the end of onboarding,
the setup is also kept as a private **setup page** in your Claude account,
titled "PE setup: <company>" (unless you choose "folder only"). Any new task finds it there,
with no folder connected, and you can open the page to see exactly what Claude
reads. Only you can open it until you share it from its Share menu; share it
with edit access to give teammates the same setup. Change the setup by asking
Claude; edits made on the page are not read.

**In Cowork, still start recurring work from the same folder** (your finance
folder is fine). Trackers and handoffs are kept there, not on the page. A
task with no folder connected runs, keeps nothing but the setup page
afterwards, and ends with a reminder to connect the folder next time.

---

## Getting started

1. **Install the plugin.** Add `pe-plugin.plugin` from this repository to
   Claude. It is the same plugin for every portco. In Cowork, connect a folder
   to the task (your finance folder is fine): your setup is saved there.

2. **Say "set us up".** `onboard-portco` tests which systems are reachable,
   loads the fund's setup file and the sector defaults before asking anything,
   then asks only for what is left: entities, fiscal and close calendars, the
   credit agreement, add-backs, definitions, the approved close policies
   (materiality tests, reconciliation tolerance, intercompany tolerance, the
   close cadence in business days) and where your system exports land. It shows
   a compact setup card to approve (what it found and confirmed, entities,
   approved policies, decisions), with the full records in a details view on
   request, and lists the gaps that affect the workflows you chose, each with
   what it limits.

3. **Approve the card.** Onboarding saves the setup in your folder (a
   hidden `.pe-plugin/` folder inside the connected folder in Cowork) and,
   unless you answer "yes, folder only", on your private setup page. Any
   new task finds it on the page, or in the same folder, so teammates working
   from a shared folder or a shared page get the same setup. Nothing about the person who ran
   setup is saved in it.

4. **From then on, describe what you need.**

**Changing the config.** Saying "we added an entity", "the credit agreement
was amended" or "refresh the config" reruns onboarding for those fields and
keeps the previous setup in a history folder. A skill that finds a blank
setting asks for it and saves your answer. Upgrading the plugin keeps your
setup: it lives in your folder, not in the plugin.

**No connectors? Every skill still works.** Each one takes an uploaded file or
reads an export folder. A scheduled CSV export is the designed route for a
system with no connector.

### Where the plugin saves things

The portco config and your working state are saved where they last between
runs, never inside the plugin: the **config** (one per company), a
**tracker** (close, AR, leakage, readiness, customer health), a **handoff** a
skill passes to the next one (the consolidated close, the
approved billing setup), and figures, reports and evidence.

| | Where it is saved |
|---|---|
| Claude Code | The plugin data folder |
| Cowork with a folder connected | A `.pe-plugin/` folder inside the connected folder |
| Chat, or Cowork with no folder | This conversation only; each file is handed to you as a download to attach next time |
| The config, anywhere Claude can save artifacts (Claude Code, chat and Cowork) | Also your private setup page in Claude, when you said yes to it at onboarding |

The plugin never calls a SharePoint, OneDrive or Google Drive write tool.
Details in `shared/state-location.md`.

### Connecting your systems

The plugin declares Microsoft 365 (`microsoft365.mcp.claude.com`), Salesforce
(`api.salesforce.com`) and Gong (`mcp.gong.io`) in `.mcp.json`, so installing
it lists them as needing sign-in; Google Drive and NetSuite are connected from
Claude's directory (a NetSuite address carries each company's own account ID).
Launch scope is narrow on purpose: **five priority
connectors**, each an existing Claude directory connector or the vendor's own
hosted MCP server, turned on by your administrator — never a custom
integration this plugin builds or hosts. A system counts as connected only
when its tools are live; until then, the skills that use it read that
system's export instead. The same rows are in `shared/connector-setup.md`.

| System | Kind | Used by | Setup |
|---|---|---|---|
| **Microsoft 365** | Claude directory connector | All 13 skills | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps. Read-only by default; Teams has no write path. Reading the collections inbox directly is turned on at setup only where your IT team allows it (Microsoft Defender can block inbox agents); otherwise the collections inbox comes in as a scheduled export |
| **Google Drive** | Claude directory connector | All 13 skills | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps. This is the Drive connection only; Gmail and Calendar are separate connectors this plugin does not use |
| **NetSuite** | Claude directory connector | onboard-portco, revenue-leakage-check, multi-entity-consolidator, close-manager, variance-drivers, ar-collections, board-pack-builder, covenant-lender-reporting, billing-setup-validator | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps |
| **Salesforce** | Hosted MCP (Salesforce's hosted MCP servers) | onboard-portco, deal-coach, customer-health-check, sales-to-cs-handoff-brief, revenue-leakage-check, ar-collections, billing-setup-validator | This plugin declares the server, so your administrator only signs in to it in Claude's connector settings; the vendor's own guide covers any org-level setup first. Reading a contract attachment needs this connector's attachment-reading capability proven at setup (see "Capability proof" below); until proven, contracts come from the contract export |
| **Gong** | Hosted MCP (Gong's vendor MCP) | onboard-portco, deal-coach, sales-to-cs-handoff-brief | This plugin declares the server, so your administrator only signs in to it in Claude's connector settings; the vendor's own guide covers any org-level setup first. Reading a raw transcript needs this connector's transcript capability proven at setup (see "Capability proof" below); until proven, transcripts come from Zoom or are pasted |

**Capability proof: Salesforce attachments, Gong raw transcripts.** A live
connector returning some data is not proof it returns a contract attachment
or a raw transcript. Onboarding checks each capability on its own, by a
sampled read, and never assumes it from this table or a vendor's marketing
page; until proven, the skill that would use it reads the file-export
alternative instead and says so.

Every other system — including two ERPs this plugin does not reach live,
Sage Intacct and Business Central, and the CRM, HR, payroll, tax, e-sign,
spend, forecast, customer-success and context systems below — reaches the
plugin as a scheduled file export. That narrows the connector menu, not the
business data: every one of these systems' data keeps working. In Cowork the
export lands in a folder recorded in the config; in chat you attach the
export file.

| System | Role | Used by | Setup |
|---|---|---|---|
| **Sage Intacct** (ERP) | File export | multi-entity-consolidator, close-manager, ar-collections | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Business Central** (ERP) | File export | onboard-portco, revenue-leakage-check, multi-entity-consolidator, close-manager, variance-drivers, ar-collections, board-pack-builder, covenant-lender-reporting, billing-setup-validator | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **HubSpot** (CRM) | File export | onboard-portco, deal-coach, customer-health-check, sales-to-cs-handoff-brief, revenue-leakage-check, ar-collections, billing-setup-validator | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Zendesk** (support) | File export | customer-health-check | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Workday** (HR and payroll) | File export | board-pack-builder (headcount, sponsor-reporting mode), covenant-lender-reporting (payroll) | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **ADP** (HR and payroll) | File export | board-pack-builder (headcount, sponsor-reporting mode), covenant-lender-reporting (payroll) | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **AR tool** | File export | ar-collections | Your administrator sets up an export into the folder recorded at setup; the plugin does not fix the export layout |
| **Collections inbox** | File export (default); Microsoft 365 when inbox-read is on | ar-collections | Your administrator schedules an export of the collections inbox into the folder recorded at setup; the plugin does not fix the export layout |
| **Zoom** (call recordings and transcripts) | File export, or a pasted transcript | deal-coach, sales-to-cs-handoff-brief | Your administrator schedules a CSV export into the folder recorded at setup; the plugin does not fix the export layout |
| **Clari + Salesloft** (forecast) | File export | onboard-portco, deal-coach | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Gainsight** (customer success) | File export | onboard-portco, customer-health-check | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Planhat** (customer success) | File export | onboard-portco, customer-health-check | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Pendo** (usage) | File export | onboard-portco, customer-health-check | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Intercom** (support) | File export | onboard-portco, customer-health-check | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Avalara** (tax) | File export | onboard-portco, billing-setup-validator | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Docusign** (e-sign) | File export | onboard-portco, revenue-leakage-check, sales-to-cs-handoff-brief, billing-setup-validator | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Ramp** (spend) | File export | onboard-portco, close-manager | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Snowflake / Databricks** (context) | File export | onboard-portco | Your administrator schedules a file export into the folder recorded at setup; the plugin does not fix the export layout |
| **Adobe InDesign** (RFP layout) | Used only where connected | onboard-portco, rfp-responder | The vendor's own guide has the steps. Without it the RFP response is a plain document |

A portco runs one ERP, one CRM and one file platform. The config records which.
Connector sign-in is always started by the owner; the plugin never attempts a
connection on anyone's behalf.

**Admin step: set ERP and CRM write tools to "always ask".** Some connectors
can write as well as read. The NetSuite connector has tools that create and
update records (`ns_createRecord`, `ns_updateRecord`), and the Salesforce
connector has create and update tools too. The plugin never calls them, but
that rule lives in its instructions. So in Claude's connector settings, set
every create, update, delete or upsert tool on your ERP and CRM connectors to
**"always ask"**. Nothing then reaches your system of record without a person
approving that one call. Details in `shared/connector-setup.md`, "Connector
tools the plugin never calls".

### Running the recurring skills automatically

Six skills are built to run unattended: `ar-collections` each morning,
`close-manager` daily during close, `variance-drivers` on day 10,
`customer-health-check` and the `deal-coach` rollup weekly, and
`revenue-leakage-check` monthly after close. An unattended run asks nobody
anything, is safe to re-run, and lists its gaps instead of stalling on them.

**What it needs from you is the trigger.** A plugin cannot wake itself up, so
schedule the run: a scheduled task in Cowork, or Claude Code's own scheduling
or cron running `claude -p`. An unattended run reads and updates its trackers
in a connected folder, so schedule it where one is connected. Saying "who do we
chase today" yourself at 8am produces the same list. Details in
`shared/scheduling.md`.

---

## What you can say

The phrases below come from each skill's own description. Any close wording
works.

| You say | Skill | What you get back |
|---|---|---|
| "set us up" · "onboard the portco" · "which of our systems can you reach" · "we added an entity" · "the credit agreement was amended" · "refresh the config" | `onboard-portco` | A setup card to approve, readiness per workflow, every gap with what it limits, and the saved config every skill reads |
| "where are we on the close" · "what's late on the close" · "run the reconciliations" · "is the deferred revenue roll-forward tied out" · "draft the close status note" | `close-manager` | Close progress and days to close, reconciliations, late tasks, and the close status file the consolidator reads |
| "consolidate the close" · "roll up the entities" · "intercompany mismatches" · "propose the eliminations" · "map the add-on's chart of accounts" | `multi-entity-consolidator` | The consolidated TB, P&L and balance sheet, FX translation, CTA and NCI, intercompany matches, and an exception list for unmapped accounts |
| "variance commentary" · "what drove gross profit" · "budget vs actual by site" · "flag the P&L outliers" · "draft the GM commentary" | `variance-drivers` | Material variances split into volume, price, mix and cost drivers, and a short commentary per site |
| "build the board pack" · "draft the board deck" · "EBITDA bridge" · "what's our adjusted EBITDA for the board" · "board KPIs for the quarter" | `board-pack-builder` (board-pack mode) | The pack in the sponsor's template, with every figure computed in code and a list of open questions for the CFO |
| "covenant test" · "compliance certificate" · "are we inside our covenants" · "bank EBITDA" · "headroom" · "13-week cash" | `covenant-lender-reporting` | Leverage, FCCR and headroom on an LTM basis, the board-to-bank EBITDA bridge, a draft compliance certificate and the 13-week cash view |
| "fill the KPI template" · "fund KPI upload" · "the fund is asking for" · "upload file for the portal" · "answer the fund's data request" | `board-pack-builder` (sponsor-reporting mode) | The fund's KPI template and upload file, tied out to the board pack, and drafted replies with sources cited |
| "run the leakage check" · "are we under-billing" · "missed escalators" · "unbilled usage" · "why doesn't CRM ARR match invoicing" | `revenue-leakage-check` | Leakage per contract, the ARR roll-forward against invoiced run-rate, and a tracker that follows each finding to resolution |
| "run collections" · "who should we chase today" · "draft the dunning emails" · "what's overdue" · "what's our DSO" · "work the collections inbox" | `ar-collections` | Aging buckets, a priority list per currency, tagged inbox replies, dunning drafts and draft ERP updates |
| "validate billing for this deal" · "check the contract against Salesforce" · "is the exemption certificate valid" · "draft the billing setup" | `billing-setup-validator` | An exception report across nine billing terms with $ at risk, and the ERP billing setup only after you approve it |
| "customer health check" · "which accounts are at risk" · "at-risk ARR" · "are onboardings on track" · "NRR and GRR" | `customer-health-check` | Onboarding milestones and a 0–100 health score per account, at-risk ARR, outreach drafts and the board-pack customer section |
| "prep me for my call" · "score this call" · "is this deal at risk" · "weekly rep rollup" · "forecast accuracy" | `deal-coach` | A call prep sheet, or a scored call with coaching notes, a follow-up email and draft CRM updates; weekly, the rep rollup |
| "handoff brief" · "hand this deal to CS" · "what did sales promise" · "uncontracted commitments" · "set up onboarding milestones" | `sales-to-cs-handoff-brief` | A CS handoff brief with every commitment checked against the signed contract, a kickoff email draft and the onboarding milestones |
| "respond to this RFP" · "draft the security questionnaire" · "should we bid on this" · "add these answers to the library" | `rfp-responder` | A go/no-go score, a response draft from the answer library, and low-confidence questions routed to named owners |

Each skill runs on its own, reading the saved handoff from an earlier skill's
own run when one exists (the consolidated close, the board pack figures, a
won deal) — see `shared/contracts/README.md`. Every skill stops at its
approval gates, says what it's waiting on, and names the file to bring back
when you pick it up in a later session.

---

## What's in this repo

| Path | What it is |
|---|---|
| `skills/` | The 13 shipped skills. Each has a `SKILL.md`, its `reference/` files and, where figures are computed, `scripts/` |
| `shared/` | Rules every skill follows, including where files live (`shared/state-location.md`), and the shared scripts (`shared/scripts/`) |
| `.claude-plugin/` | The plugin manifest and the marketplace entry |
| `.mcp.json` | The connectors the plugin declares: Microsoft 365, Salesforce and Gong |
| `pe-plugin.plugin` | The installable bundle: everything above, zipped. The same file for every portco; no company setup ships in it |
