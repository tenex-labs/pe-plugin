# Connector setup — every system the plugin reads, in one table

**This is the only place these rows are written.** `onboard-portco`, every
skill that depends on a system, and any answer to "is X connected" or "which
systems can you reach" **quote the row below exactly**. The plugin's README
repeats the table.

**Who sees what.** A row is quoted word for word when someone asks about that
system ("is X connected", "how do I set this up"), and in the support view of
[run-ux.md](run-ux.md) when it is asked for. The CFO's own summary names only
what is live, in one line, and raises a system that is not live at the
workflow it blocks, by impact, in the decision form of [run-ux.md](run-ux.md).
The Setup cells are written to be read to a customer as they are.

**Never describe a setup step that is not in this table.** Not "install it from
the connector directory," not "sign in and authorise," not a server URL, not a
vendor page. Where a customer needs a step this table does not have, say the
vendor's own setup guide has the steps, without naming a URL.

**Five priority connectors, enabled by the user.** This launch's live-connector
story is narrow on purpose: Salesforce, NetSuite, Gong, Microsoft 365 and
Google Drive — existing Claude or vendor-native connectors the portco's
administrator turns on, never a custom integration this plugin builds or
hosts. **A system counts as connected only with a vendor-native MCP server**
(checked against vendor documentation on 28 Sep 2026); third-party bridges
(CData, Composio, community GitHub servers) do not count. Every other system —
Sage Intacct, Business Central, HubSpot, Workday, ADP, Zoom, and the rest of
this file's second table — is file-export only for this launch, whatever its
own vendor connector story is elsewhere. That narrows the connector menu, not
the business data: every one of those systems' data keeps working, read from
a scheduled export instead of a live connector.

**Systems are alternatives.** A portco runs one ERP (NetSuite, Business Central
or Sage Intacct), one CRM (Salesforce or HubSpot) and one file platform
(Microsoft 365 or Google Drive). The config records which one the portco
uses for each role, and the export folder path for each file-export system (see
[contracts/onboarding-config.md](contracts/onboarding-config.md)).
`onboard-portco` is in every "Used by" cell because its skill card names
"all connected systems."

---

## Declared servers, and the ones each company connects itself

The plugin's `.mcp.json` declares three servers with one address for every
customer: Microsoft 365 (`microsoft365.mcp.claude.com`, the same server as
Claude's directory connector, so it is not listed twice), Salesforce
(`api.salesforce.com`) and Gong (`mcp.gong.io`). Installing the plugin lists
them as needing sign-in, never as failed. Salesforce and Microsoft 365 also
need an administrator to enable them for the organization before anyone can
sign in. Google Drive and NetSuite are not declared: Drive is turned on from
Claude's directory, and a NetSuite address carries the company's own account
ID, so each company connects its own NetSuite from the directory. **A system counts as connected only when its
tools are live in the session.** Until then the skills that use it read that
system's export folder, and the main reply says "not connected yet: your
administrator adds its connector", never a fault in the system.

---

## Connected systems (vendor-native) — the five priority connectors

| System | Kind | Used by | Setup |
|---|---|---|---|
| **Microsoft 365** | Claude directory connector | All 13 skills | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps. Read-only by default; Teams has no write path. Reading the collections inbox directly is turned on at setup only where your IT team allows it (Microsoft Defender can block inbox agents); otherwise the collections inbox comes in as a scheduled export |
| **Google Drive** | Claude directory connector | All 13 skills | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps. This is the Drive connection only; Gmail and Calendar are separate connectors this plugin does not use |
| **NetSuite** | Claude directory connector | onboard-portco, revenue-leakage-check, multi-entity-consolidator, close-manager, variance-drivers, ar-collections, board-pack-builder, covenant-lender-reporting, billing-setup-validator | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps |
| **Salesforce** | Hosted MCP (Salesforce's hosted MCP servers) | onboard-portco, deal-coach, customer-health-check, sales-to-cs-handoff-brief, revenue-leakage-check, ar-collections, billing-setup-validator | This plugin declares the server, so your administrator only signs in to it in Claude's connector settings; the vendor's own guide covers any org-level setup first. Reading a contract attachment needs this connector's attachment-reading capability proven at setup (see "Capability proof" below); until proven, contracts come from the contract export |
| **Gong** | Hosted MCP (Gong's vendor MCP) | onboard-portco, deal-coach, sales-to-cs-handoff-brief | This plugin declares the server, so your administrator only signs in to it in Claude's connector settings; the vendor's own guide covers any org-level setup first. Reading a raw transcript needs this connector's transcript capability proven at setup (see "Capability proof" below); until proven, transcripts come from Zoom or are pasted |

### Capability proof: Salesforce attachments, Gong raw transcripts

Most of a connector's rows above are checked at setup by **reachability**: are
its tools live, do they return. Two specific capabilities are checked
separately, because a live connector returning *some* data is not proof it
returns *this* data, and the vendor's documented capabilities change without
this file being updated the same day:

- **Salesforce: reading a contract attachment** (not just opportunity or
  account fields).
- **Gong: reading a call's raw transcript** (not just the call record).

`onboard-portco` records each as its own dimension in
`meta.source_readiness.<system>.capabilities`, proven only by a sampled read
in the session, never assumed from this file's prose or a vendor's marketing
page: `true` once a real read returns the content, `false` once a real read
is attempted and comes back empty or refused, `not checked` otherwise. **Not
checked is never treated as working.** A skill that would read an attachment
or a transcript checks this dimension first; where it is not `true`, the
skill reads the file-export alternative (the contract export, a Zoom export
or a pasted transcript) and says so, never silently retries the connector
call that already failed.

---

## File-export systems

Each sends a scheduled export into a folder whose path is recorded in the
config at onboarding; the skill reads that folder and leads with the export's
"as of" date. This table is where every system outside the five priority
connectors lives for this launch — including two ERPs this plugin does not
reach live, Sage Intacct and Business Central, and the CRM, HR, payroll,
tax, e-sign, spend, forecast, customer-success and context systems a portco
may already have a live connector for elsewhere. The data itself is always
supported; only the live-connector path is narrowed.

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
| **Adobe InDesign** (RFP layout) | File export (a layout file or template the portco provides) | onboard-portco, rfp-responder | The portco gives a template or layout file if styled output is wanted; the plugin does not fix its format. No live connector is tested for this system. Without a template the RFP response is a plain document |

The data foundation also sends these through export folders, each path in the
config: product analytics, support ticketing, billing, contract storage
(including Salesforce contract PDFs until attachment-reading capability is
proven), and project trackers and procurement portals. A system with no row
here — SAP, for instance — is set up the same way: `onboard-portco` records
an export folder for it directly; there is no live-connector path to check
first.

---

**Connector auth is always owner-initiated.** The plugin never attempts a
connection on anyone's behalf, so "did you try connecting it?" has one answer:
no, and here is that system's row.

**Reported live only when its tools exist in the session.** A connector is
live when its tools are present and return for this account — not because the
config names it, and not because someone says it is set up. When the system the
config names is not live, the skill reads its export folder if the config has
one, says it did, and leads with the export's "as of" date.

---

## Reading a workbook

Microsoft 365 and Google Drive can stop returning a large workbook part
way through: a 16-sheet setup workbook may come back with only its first few
sheets. So a workbook is read **sheet by sheet**:

1. **List the sheets first**, by name, and say how many there are.
2. **Read each sheet on its own.** Keep a record of which sheets returned
   rows and which did not.
3. **Name every sheet that did not come back**, and ask for it in one line:
   *"Sheets 4–16 of the setup workbook were not read (Policies, Close
   calendar, ...). Upload the file here, or tell me which sheets hold the
   close policies."*
4. **A sheet that was not read is never empty.** Nothing on it is "not
   stated" or "blank in the workbook"; it is **not read**, per rule 10 of
   [absent-is-not-zero.md](absent-is-not-zero.md). A value it might hold is
   asked for, not assumed absent.

An uploaded copy of the file wins over the connector read for the sheets the
connector did not return. Say which copy each value came from.

---

## Connector tools the plugin never calls

Some connectors can write to the system they connect to. The plugin never
calls a tool that creates, updates, deletes or upserts a record in an ERP or
CRM, whatever the request and whoever approves it (see the write guard in
[approval-gates.md](approval-gates.md)). By name, these are never called:

- **NetSuite:** `ns_createRecord`, `ns_updateRecord`, and any other NetSuite
  tool that creates, updates, deletes or upserts a record.
- **Salesforce:** any create, update, delete or upsert tool (records, fields,
  opportunities, accounts, contacts).
- **Any other connector reached at setup** (Gong, Microsoft 365, Google
  Drive): any tool whose name or description says create, update, delete,
  upsert, post or write.

Read tools (search, get, list, query, run a saved search or report) are the
only connector tools a skill uses on an ERP or CRM.

**Note for your administrator.** In Claude's connector settings, set the
NetSuite and Salesforce tools that create or update records to "always ask".
The plugin does not call them, and this setting means nothing can write to
those systems without a person approving it first.
