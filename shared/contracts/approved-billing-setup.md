# Contract: the approved billing setup

**Emitted by** `billing-setup-validator`
**Consumed by** `ar-collections`
**Contract version** 1.3

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

Billing is validated at deal close, and collections works the resulting
invoices. Between the two sits one gate: **the ERP billing setup is drafted
only once the exception report is approved.** So this
payload exists only after that approval, and it carries the approval in it
(rule 9). A consumer must never infer that a setup was approved from the fact
that one exists.

It carries the billing terms the validator extracts, as approved,
with the exception report they were approved against. Those are the terms the
customer signed up to — bill-to, payment terms, billing frequency, PO
requirement — which is what collections is working against when an invoice
goes overdue.

**ar-collections reads it as context.** Its own inputs are the ERP, the AR
tool export, the CRM and the inbox. It reads this payload as context for the
account: the terms the customer agreed to. The ERP stays the only source of
open invoices, due dates and payments.

**It is saved.** The producer saves each payload to
`${CLAUDE_PLUGIN_DATA}/handoffs/approved-billing-setup-<opportunity_id>.yaml`,
per [../state-location.md](../state-location.md), and ar-collections reads the saved payload for an account from there on
later runs.

**The digests are written and checked in code.** The producer saves the
payload with `billing_setup.py emit`, which records the approval with
`pc.approval_record`; the consumer runs `billing_setup.py verify` (the same
script, [../../skills/billing-setup-validator/scripts/billing_setup.py](../../skills/billing-setup-validator/scripts/billing_setup.py))
before it uses a setup, which hashes the inputs again with `pc.stale_inputs`
and applies the missing-behavior table below, one opportunity at a time.

**The ERP setup is a draft a person enters.** The payload says the setup was
drafted, never that it was entered, posted or created in the ERP.

---

## Fields

### Identity and approval

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.3"`. A consumer reads 1.2 the same way |
| `portco` | string | Required | Rule 8 |
| `opportunity_id` / `opportunity_id_verbatim` | string | Required | The closed-won deal. Rule 4 |
| `account_id` / `account_id_verbatim` | string | Required | The CRM account |
| `contract_ref` | `{document, system, via, sha256}` | Required | Salesforce attachment, Docusign or file export. Rule 7. `sha256` (v1.2) is the digest of the contract file as read and approved |
| `approval_state` | enum | Required | `approved`. The producer emits no payload before the exception report is approved, or after it is rejected, so `draft` and `rejected` are never emitted. A payload carrying any other value is handled per the missing-behavior table |
| `approved_by` | string or null | Required to act | The person who approved the exception report. No approver role is fixed; the person is named |
| `approved_at` | timestamp with zone or null | Required to act | |
| `approved_artifact_digest` | string (sha256) | Required to act | v1.2, rule 9. The digest of the exception report exactly as shown for approval |
| `input_digests` | map of name → sha256 | Required to act | v1.2, rule 9. The contract file, the CRM quote or opportunity read, and the config, as read for the approved report |
| `input_paths` | map of name → path | Optional | v1.3. Where each input in `input_digests` was read, under the same names, so a consumer can hash it again. Absent: the consumer supplies the current files itself |
| `exception_report_path` | string | Optional | v1.3. The saved exception report, so a consumer can hash it again |
| `erp_setup_state` | enum | Required | `drafted`. Never `entered` |

### The nine billing terms, as approved

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `bill_to_entity` | string | Required | |
| `bill_to_address` | `{lines, state, country}` | Required | `state` is the one the tax check compared |
| `price` | `{amount, currency, per}` | Required | Rule 5. `per` states the unit and period the price is for |
| `quantity` | number | Required | |
| `term_months` | integer | Required | |
| `billing_frequency` | string | Required | E.g. `annual`, `quarterly`, `monthly` |
| `payment_terms` | string | Required | Verbatim from the contract, e.g. "Net 45" |
| `po_required` | boolean | Required | |
| `tax_status` | `{exempt, certificate}` | Required | `certificate`: `{id, state, expiry}` or null |
| `total_contract_value` | `{amount, currency}` | Required | |

### The exception report it was approved against

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `exception_report.ref` | string | Required | |
| `exception_report.sha256` | string | Required | v1.2. Digest of the saved exception report file. Equals `approved_artifact_digest` |
| `exception_report.exception_count` | integer | Required | |
| `exception_report.dollar_at_risk` | `{amount, currency}` | Required | Contract value on any mismatched line |
| `exception_report.exceptions` | list of `{term, contract_value, crm_value, kind}` | Required | Present even when empty. `kind` is `field_mismatch`, `contract_value` or `tax` |
| `exception_report.first_invoice_date` | `{date, source}` or null | Degrades | Used by the tax check. Asked for at run time; `source` is "supplied in chat, <date>" |

---

## What is deliberately not on this contract

- **Invoices, due dates and payments.** They are created after this payload is
  emitted and live in the ERP. ar-collections reads them there.
- **The ERP setup itself.** It is a draft a person enters. The payload records
  that it was drafted, and its approved terms; the ERP record, once a person
  creates it, is the ERP's.
- **Leakage findings.** revenue-leakage-check runs on its own monthly cadence
  and does not consume this payload.

---

## Worked example

Approved with two exceptions shown to and approved by the controller.

```yaml
contract: approved-billing-setup
contract_version: "1.3"
portco: "Example Co"
opportunity_id: "006Hx0000RZ8Q1"
opportunity_id_verbatim: "Customer A - Core Platform - FY27"
account_id: "001Hx0000LKVW3"
account_id_verbatim: "Customer A School District"
contract_ref: {document: "Customer A MSA and Order Form (signed).pdf", system: docusign, via: connector, sha256: "a3c1e5f7092b4d6e8f0a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6"}
approval_state: approved
approved_by: "Controller"
approved_at: 2026-10-03T10:45:00-06:00
approved_artifact_digest: "e7d2b9c4a1f03856d7c2e1b0a9f8e7d6c5b4a3928170f6e5d4c3b2a1f0e9d8c7"
input_digests:
  "Customer A MSA and Order Form (signed).pdf": "a3c1e5f7092b4d6e8f0a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6"
  "salesforce-quote-006Hx0000RZ8Q1.json": "0c9b8a7f6e5d4c3b2a1908f7e6d5c4b3a29180f7e6d5c4b3a2918070f6e5d4c3"
  "pe-config.yaml": "4b3a29180f7e6d5c4b3a2918070f6e5d4c3b2a1908f7e6d5c4b3a291807f6e5d"
input_paths:
  "Customer A MSA and Order Form (signed).pdf": "/exports/contracts/Customer A MSA and Order Form (signed).pdf"
  "salesforce-quote-006Hx0000RZ8Q1.json": "evidence/salesforce/salesforce-quote-006Hx0000RZ8Q1.json"
  "pe-config.yaml": "config/pe-config.yaml"
exception_report_path: "figures/billing-setup-validator-006Hx0000RZ8Q1.json"
erp_setup_state: drafted

bill_to_entity: "Customer A School District"
bill_to_address: {lines: ["400 Main St", "Accounts Payable"], state: "MN", country: "US"}
price: {amount: 2400, currency: USD, per: "seat per year"}
quantity: 50
term_months: 36
billing_frequency: annual
payment_terms: "Net 45"
po_required: true
tax_status: {exempt: true, certificate: {id: "MN-EX-55821", state: "MN", expiry: 2027-06-30}}
total_contract_value: {amount: 360000, currency: USD}

exception_report:
  ref: "billing-setup-validator / 006Hx0000RZ8Q1 / 2026-10-02"
  sha256: "e7d2b9c4a1f03856d7c2e1b0a9f8e7d6c5b4a3928170f6e5d4c3b2a1f0e9d8c7"
  exception_count: 2
  dollar_at_risk: {amount: 360000, currency: USD}
  exceptions:
    - {term: payment_terms, contract_value: "Net 45", crm_value: "Net 30", kind: field_mismatch}
    - {term: po_required, contract_value: true, crm_value: false, kind: field_mismatch}
  first_invoice_date: {date: 2026-10-15, source: "supplied in chat, 2026-10-02"}
```

The contract value check passes: 2,400 × 50 × 36 ÷ 12 = 360,000, the quote's
total contract value. The tax check passes: the certificate expires 30 June
2027, after the first invoice date, and its state matches the bill-to state.
Both exceptions are on the one contract line, so $ at risk is that line's
contract value, $360,000, counted once.

---

## Missing behavior for the consumer

| Situation | What `ar-collections` does |
|---|---|
| No payload for an account | Optional. ar-collections works from the ERP, AR tool export, CRM and inbox, its own inputs |
| `approval_state` is not `approved` | Required. Do not treat the terms as agreed; say the billing setup for that account is unapproved |
| `approved_by` or `approved_at` null with `approval_state: approved` | Required. Treat as unapproved; approval is never inferred |
| `erp_setup_state` is `drafted` and the ERP has no invoice yet | Degrades. Say the setup was drafted and no invoice is in the ERP yet; nothing is overdue that has not been invoiced |
| `payment_terms` differs from the ERP invoice's terms | Degrades. Report the difference as a finding beside the account; use the ERP's due date for days past due, per ar-collections' formula |
| `exception_report.exceptions` not empty | Optional for collections. The exceptions were approved before the payload existed |
| `approved_artifact_digest` or `input_digests` absent (a payload older than v1.2) | Required. Treat as unapproved for that opportunity: what the yes covered cannot be shown |
| The current contract file's sha256 differs from `contract_ref.sha256`, or any `input_digests` entry differs from the current input | Required. The approval is stale **for this opportunity only**: treat its setup and anything built from it (the first invoice check) as unapproved, name the changed input, and leave every other opportunity's approval standing (rule 9) |
| `exception_report.sha256` differs from `approved_artifact_digest`, or the saved exception report no longer hashes to it | Required. Treat as unapproved: the report saved is not the one approved |
| A recorded input cannot be found to hash again | Required. Treated as changed: stale for this opportunity only, the input named |
