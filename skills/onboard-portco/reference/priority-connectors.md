# The five priority connectors: reachability, required data, capability proof

Loaded at Step 2. These are the plugin's launch-scope live connectors —
existing Claude or vendor-native connectors the portco's administrator turns
on, never a custom integration this skill or any skill builds. Every other
system a chosen module needs is never tested here; it is a file-export system
by default, recorded directly in Group 10 (`export_folders`). The rows below
are quoted word for word from
[../../../shared/connector-setup.md](../../../shared/connector-setup.md); that
file is the only place they are written.

| System | Kind | Used by | Setup |
|---|---|---|---|
| **Microsoft 365** | Claude directory connector | All 13 skills | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps. Read-only by default; Teams has no write path. Reading the collections inbox directly is turned on at setup only where your IT team allows it (Microsoft Defender can block inbox agents); otherwise the collections inbox comes in as a scheduled export |
| **Google Drive** | Claude directory connector | All 13 skills | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps. This is the Drive connection only; Gmail and Calendar are separate connectors this plugin does not use |
| **NetSuite** | Claude directory connector | onboard-portco, revenue-leakage-check, multi-entity-consolidator, close-manager, variance-drivers, ar-collections, board-pack-builder, covenant-lender-reporting, billing-setup-validator | Your administrator connects it in Claude's connector settings; the vendor's own guide has the steps |
| **Salesforce** | Hosted MCP (Salesforce's hosted MCP servers) | onboard-portco, deal-coach, customer-health-check, sales-to-cs-handoff-brief, revenue-leakage-check, ar-collections, billing-setup-validator | This plugin declares the server, so your administrator only signs in to it in Claude's connector settings; the vendor's own guide covers any org-level setup first. Reading a contract attachment needs this connector's attachment-reading capability proven at setup (see "Capability proof" below); until proven, contracts come from the contract export |
| **Gong** | Hosted MCP (Gong's vendor MCP) | onboard-portco, deal-coach, sales-to-cs-handoff-brief | This plugin declares the server, so your administrator only signs in to it in Claude's connector settings; the vendor's own guide covers any org-level setup first. Reading a raw transcript needs this connector's transcript capability proven at setup (see "Capability proof" below); until proven, transcripts come from Zoom or are pasted |

---

## Reachability and required data, per connector

For each of the five, test only when a chosen module needs it (the "Systems
tested" column of the module map in
[cfo-interview.md](cfo-interview.md)). Record what the connector's tools
actually return for this account — record types and field names, never the
vendor's documented shape — into `meta.source_readiness.<system>`, per the
dimensions in [config-schema.md](config-schema.md) ("Source readiness"):
`reachable`, `readable`, `identity_confirmed`, `keys_present`,
`coverage_window`, `as_of`, `freshness_limit`. `reachable`, `readable` and
`keys_present` are booleans; `coverage_window` and `as_of` are typed values
(a date range, a timestamp) and pass only when present **and** adequate for
the module (the window reaches the period needed; the date is within any
freshness limit the company set) — a date that exists but doesn't cover what
the module needs is not a pass. A system is ready for a module only when
every dimension that module needs passes; `not checked` and an insufficient
typed value are both treated as not ready.

| System | `readable` means | `keys_present` means |
|---|---|---|
| Microsoft 365 | The file and folder listings the chosen modules need came back | The paths and file ids the modules join on |
| Google Drive | The file and folder listings the chosen modules need came back | The file ids the modules join on |
| NetSuite | Entity, trial-balance and transaction record types the chosen modules need came back | The entity and account ids the modules join on |
| Salesforce | Opportunity, account and contact record types came back | The opportunity and account ids the modules join on |
| Gong | Call records came back | The call ids the modules join on |

## Capability proof: Salesforce attachments, Gong raw transcripts

A live connector returning *some* data is not proof it returns *this* data.
Two capabilities are checked on their own, by a sampled read in this session,
never assumed from this file's prose or a vendor's marketing page:

- **Salesforce: reading a contract attachment** (not just opportunity or
  account fields).
- **Gong: reading a call's raw transcript** (not just the call record).

Record each as `meta.source_readiness.<system>.capabilities.<name>`:
`attachments_readable` for Salesforce, `raw_transcripts` for Gong. Each is
`true` once a real sampled read returns the content, `false` once a real read
is attempted and comes back empty or refused, and `not checked` when no
module this run needs it or no sample was available to read. **`not checked`
is never treated as working, and is never upgraded to `true` without a new
read.** Only a chosen module that needs the capability triggers the check; a
finance-only setup never probes Gong, and a commercial-only setup with no
contract-reading module never probes Salesforce attachments.

Where the capability is not `true`, the skill that would use it reads the
file-export alternative named in the row above (the contract export, a Zoom
export, or a pasted transcript) and says so in plain words — never a silent
retry of the connector call that already failed, and never presented as a
fault in Salesforce or Gong.

## Everything else is file-export, by default

A system outside these five — Sage Intacct, Business Central, a CRM other
than Salesforce, HR and payroll exports, tax, e-sign, spend, forecast,
customer-success, support, usage or context sources, or any system named for
the first time ("we use SAP") — is never probed for a live connector here.
It goes straight to Group 10 (export folders): ask where its export lands,
record the path, and check it exists through the live files connector at
Step 5. The business data these systems carry is fully supported; only the
live-connector check is skipped, by design, for this launch. See
[../../../shared/connector-setup.md](../../../shared/connector-setup.md)
("File-export systems") for the full list and each system's role.
