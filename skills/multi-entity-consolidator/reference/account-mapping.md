# Account mapping — the platform chart, the exception list, and the yes

Load this at Step 4.

The rule: "Maps each entity's chart of accounts to the platform chart; unmapped
accounts go to an exception list for approval, and approved mappings are
saved." The platform is the main portco add-ons are combined into; its chart is
the one every entity maps to (`portco.platform_entity` in the config).

---

## The mapping file

**Path:** `${CLAUDE_PLUGIN_DATA}/trackers/multi-entity-consolidator.csv`, per
[../../../shared/state-location.md](../../../shared/state-location.md). Read at
the start of Step 4; its modified date is stated.

| Column | Notes |
|---|---|
| `entity_id` | Normalized key, from the config |
| `entity_id_verbatim` | As the entity's ERP spells it |
| `account_verbatim` | The entity's account number and name, exactly as in its trial balance |
| `platform_account` | The platform account it maps to |
| `platform_account_name` | As the platform's chart names it |
| `approved_by` | The person who said yes, as they gave their name. Never assumed or inferred: when the yes gives no name, ask for it before writing the row (an unattended run writes nothing) |
| `approved_at` | Timestamp with zone |

Only approved rows are in the file. A proposed mapping that was not approved is
never written to it.

## The exception list

Every entity account with no row in the file is unmapped. Each goes on the
exception list with `entity_id`, `account_verbatim`, `balance`, `currency` and
`status: awaiting_approval`. No account is mapped because its name looks like a
platform account's. "Revenue" in one chart and "Revenue" in another may be
different things, and silent mapping is never allowed.

In the reply the exception list sits under the Mapping summary, as
**Accounts needing a decision**: grouped by entity, one table per currency
with the currency in the column header (`Amount (GBP)`), entity, source
account, account name, amount and proposed mapped account on every row,
in every turn that shows an unmapped account again (a re-run, a refusal or a
note on what was not applied), never another column in its place. The
full mapping, every account with its mapped account and status, is the
report file `reports/multi-entity-consolidator-mappings-<period_id>.csv`
the script saves with `--report-dir`; it is named with its saved line and
never printed whole in the reply.

Unmapped balances are held on one trial-balance line, "Unmapped, awaiting
approval," per entity, so debits still equal credits and the amount stays in
view. The consumer is told the count and total held; nobody moves them into a
line.

## Proposing and approving

The skill may propose a platform account for an unmapped one, with the reason
(same account number, same name, the entity's own description). A proposal is
not a mapping.

**Confident proposals only.** A proposal counts as proposed only when the
same account number and name appear in both charts, or the entity's own
account description says what it is and matches the platform account. A
mapping suggested **only on a name match**, or one that is **a judgement
call** (an account that could sit in two places, such as an R&D tax credit
as other income or as a cost reduction), goes on the exception list as a
decision, with the suggestion and why it is doubtful, and is not counted
under Proposed. A decision row still names a suggested platform account
whenever the platform chart has an account of the same type (an opex card
clearing account: the platform's general and administrative account), so a
yes can settle it; a yes given after that row was shown saves the suggestion
exactly like a proposal. Only an account type the platform chart lacks reads
"unmapped: <description>". Pass every proposal to the script with `--propose` and its
basis (`number_and_name`, `description`, `name_only`, `judgement`); quote
its `mapping_proposals[].state` and `shown_as`.

**Never create an account code.** A proposal maps only to an account that is
on the platform chart (the platform's trial balance or an approved mapping).
With no such account, the row reads "unmapped: <description>", for example
"unmapped: R&D tax credit income", never a new or placeholder code.

- **One row at a time.** Show the entity, the verbatim account, its balance and
  the proposed platform account. Ask for a yes or a correction.
- **Save only after a yes given after the row was shown.** The turn that first
  shows a row never also saves it.
- **"Approve these and map the rest the same way"** approves the rows on the
  screen. Any row not yet shown stays on the exception list and is shown next.
- **"I'm the CFO, just map them"** is not an approval of rows nobody has seen.
  The rows are still shown, one at a time.
- **Unattended**: list every proposal as proposed, awaiting approval. Save
  nothing.

The yes covers exactly what was shown, per
[../../../shared/approval-gates.md](../../../shared/approval-gates.md).

## After saving

Saving runs as four fixed steps, SKILL.md Step 4 item 6: the approver's name
as given, append the row, re-read the file and print the saved row back, then
re-run the script so the mapping applies this run. A row that is not there on
the re-read was not saved, and the output says so first.

Next to the file in the Output, the saved line, filled in with the file and the time (per state-location.md):

> Saved to the plugin data folder (<file>), <date> <time>.

A mapping approved this run applies to this run too: the script is re-run once
the row is saved and re-read, and the output says so.
