# The ERP billing setup draft and the approved payload

Load at Step 9, and only after the exception report is approved. The payload
shape is fixed by
[../../../shared/contracts/approved-billing-setup.md](../../../shared/contracts/approved-billing-setup.md);
this file says how this skill fills it. Do not add fields the contract does
not have.

---

## Before anything is drafted

The yes must:

- come after the full exception report, with its exceptions, count and $ at
  risk, was shown in this conversation;
- be given in a later turn than the one that first showed the report;
- be a yes to this report, not "go ahead," "carry on," or a statement that
  someone else approved it elsewhere.

If any of the three is missing, the setup is not drafted. Say what is needed.

---

## The ERP billing setup draft

An internal draft for the person who enters billing in the ERP. Not house
styled as an outbound document; it never leaves the portco. It carries:

- the customer and bill-to entity, with the CRM's verbatim account name;
- the bill-to address;
- price (amount, currency, per), quantity, term months, billing frequency;
- payment terms, verbatim from the contract;
- PO requirement;
- tax status and the certificate id, state and expiry;
- total contract value;
- the first invoice date, with its source.

It says, in words, that it is a draft for a person to enter, and that the
ERP has not been changed.

The setup carries the contract's terms. What approving an exception means for
the CRM value (whether someone corrects the CRM) is not set;
the skill does not write to the CRM either way.

---

## The payload

Saved by `billing_setup.py emit`, never by hand, and never printed in the reply (the full
file is an admin export, on request only). Write the approved fields below to
a JSON file, then run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/billing-setup-validator/scripts/billing_setup.py" emit \
  --fields <approved fields.json> \
  --report "<data folder>/figures/billing-setup-validator-<opportunity_id>.json" \
  --contract-file <the signed contract file read> \
  --crm <the CRM quote or opportunity file read, or its evidence capture> \
  --config <the config path setup printed> \
  --approved-by "<name>" --approved-at <timestamp with zone> \
  --out "<data folder>/handoffs/approved-billing-setup-<opportunity_id>.yaml"
```

It writes `contract: approved-billing-setup`, `contract_version: "1.3"`, the
release envelope (`release_state: approved`), and the fields it
fills (marked below), checks the file and prints the saved line. Exit 2 is a
refusal: an approver or time missing, an input that cannot be read, or a
required field missing; nothing is saved. Fields, in the contract's order:

| Field | Filled from |
|---|---|
| `portco` | `meta.portco` in the config |
| `opportunity_id`, `opportunity_id_verbatim` | The CRM opportunity |
| `account_id`, `account_id_verbatim` | The CRM account |
| `contract_ref` | `{document, system, via}` from Step 3; `emit` adds `sha256` |
| `approval_state` | `approved`, the only value: no payload is built before approval or after rejection |
| `approved_by` | The name the approver gives in the conversation |
| `approved_at` | Timestamp with zone of the yes: read the clock when the yes arrives (`date`) and write it in `portco.timezone` (for example `2026-10-05T14:20:00-06:00`). Never a date alone |
| `approved_artifact_digest`, `input_digests`, `input_paths`, `exception_report_path` | `emit`: the saved exception report and the inputs, hashed at the yes |
| `erp_setup_state` | `drafted`. Never `entered` (`emit`) |
| The nine terms and `total_contract_value` | Step 4, as approved |
| `exception_report.ref`, `exception_count`, `dollar_at_risk`, `exceptions` | Step 8, exactly as shown; `emit` adds `sha256` |
| `exception_report.first_invoice_date` | `{date, source: "supplied in chat, <date>"}`, or null |

Who should approve is not set by the plugin; the skill
records who did.

The payload is saved to
`${CLAUDE_PLUGIN_DATA}/handoffs/approved-billing-setup-<opportunity_id>.yaml`,
per [../../../shared/state-location.md](../../../shared/state-location.md),
replacing any earlier one for that opportunity. In the reply, in its place:
"Saved the approved billing setup for AR collections: Saved to the plugin data
folder (handoffs/approved-billing-setup-<opportunity_id>.yaml), <date> <time>." `ar-collections` reads it from there.
